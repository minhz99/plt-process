"""
Dịch một danh sách câu qua Google (dự phòng MyMemory): khử trùng, bộ đệm,
chia nhóm, chạy song song, thử lại và ngắt mạch khi mất mạng.
"""
from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import quote_plus

from modules.translate.docx_text import TAG_RE, normalize_tags, strip_tags

try:
    from deep_translator import GoogleTranslator, MyMemoryTranslator
    from deep_translator.exceptions import (
        LanguageNotSupportedException,
        NotValidLength,
        NotValidPayload,
        TranslationNotFound,
    )
    DEEP_TRANSLATOR_AVAILABLE = True
except ImportError:
    GoogleTranslator = MyMemoryTranslator = None
    DEEP_TRANSLATOR_AVAILABLE = False

    class TranslationNotFound(Exception):
        pass

    class NotValidLength(Exception):
        pass

    class NotValidPayload(Exception):
        pass

    class LanguageNotSupportedException(Exception):
        pass

_sleep = time.sleep

LANGUAGE_CODES = {
    code: code for code in (
        'auto', 'vi', 'en', 'zh-CN', 'zh-TW', 'ja', 'ko', 'fr', 'de', 'ru', 'es', 'th', 'lo', 'km')
}

_MYMEMORY_CODES = {
    'vi': 'vi-VN', 'en': 'en-US', 'zh-CN': 'zh-CN', 'zh-TW': 'zh-TW', 'ja': 'ja-JP',
    'ko': 'ko-KR', 'fr': 'fr-FR', 'de': 'de-DE', 'ru': 'ru-RU', 'es': 'es-ES',
    'th': 'th-TH', 'lo': 'lo-LA', 'km': 'km-KH',
}
_MYMEMORY_ERRORS = ('MYMEMORY WARNING', 'INVALID', 'QUERY LENGTH LIMIT', 'PLEASE SELECT')
_NO_SPACE_TARGETS = ('zh-CN', 'zh-TW', 'ja', 'th', 'lo', 'km')
_CONTENT_ERRORS = (TranslationNotFound, NotValidLength, NotValidPayload, LanguageNotSupportedException)

_MAX_LINES = 15
_MAX_CHARS = 1500
_MAX_BYTES = 8000
_WORKERS = 4
_TIMEOUT = 15
_RETRY_DELAYS = (1, 2, 4)
_BREAKER_LIMIT = 3
_CACHE_MAX = 20000

_cache: OrderedDict = OrderedDict()
_cache_lock = threading.Lock()


class TranslateError(RuntimeError):
    """Không thể dịch (thiếu thư viện)."""


@dataclass
class TranslateResult:
    translations: dict[str, str]
    failed: list[str]
    network: bool


# ── Câu nào cần dịch ───────────────────────────────────────────────────────

_STANDALONE_UNITS = (
    'Wh kWh MWh GWh TWh W kW MW GW VA kVA MVA kVAh VAr VAR kVAr kVAR kvar MVAr MVAR '
    'kvarh kVArh MVArh mV kV mA kA Hz kHz MHz GHz Ω mΩ kΩ MΩ m2 m² m3 m³ Nm3 Nm³ '
    'cm2 cm² m3/h m³/h Nm3/h Nm³/h mm cm km kg mg kg/h t/h l/s l/h l/min km/h m/s '
    'J kJ MJ GJ TJ kcal kcal/h BTU BTU/h TOE kgOE tCO2 kgCO2 Pa kPa MPa mbar '
    'kgf/cm2 kg/cm2 kgf/cm² kg/cm² °C °F rpm dB dBA lm lm/W kWh/m2 kWh/m² kWh/m3 '
    'kWh/m³ kWh/kg W/m2 W/m²'
).split()
_OTHER_UNITS = 'm g l ml v w a ma bar psi fps kb mb gb tb % px pt em rem'.split()


def _alternation(units):
    return '|'.join(re.escape(u) for u in sorted(set(units), key=len, reverse=True))


_URL_RE = re.compile(r'(https?://\S+|www\.\S+|[\w\.-]+@[\w\.-]+\.\w+|[a-zA-Z]:\\[\S\\]+)')
_LETTER_RE = re.compile(r'\(?[a-zA-Z]\)?[\.\:\-]?')
_STANDALONE_RE = re.compile(r'[\(\[]?\s*(?:%s)\s*[\)\]]?[.,:;]?' % _alternation(_STANDALONE_UNITS))
_NUMBER_RE = re.compile(
    r'([\d\s.,+\-±~/:×xX*()–—≤≥<>=≈%%$€£¥₫]*)(?:%s)?\s*'
    % _alternation(_STANDALONE_UNITS + _OTHER_UNITS),
    re.IGNORECASE)
_ROMAN_LIKE_RE = re.compile(r'\(?([IVXLCDM]+|[ivx]+)[.):\-]*')
_ROMAN_RE = re.compile(r'M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})')


def should_translate(text: str) -> bool:
    """False cho số, đơn vị đo, ký hiệu, URL, chỉ mục... (giữ nguyên gốc)."""
    s = strip_tags(text).strip()
    if not s or not any(c.isalpha() for c in s):
        return False
    if _URL_RE.fullmatch(s) or _LETTER_RE.fullmatch(s) or _STANDALONE_RE.fullmatch(s):
        return False
    number = _NUMBER_RE.fullmatch(s)
    if number and any(c.isdigit() for c in number.group(1)):
        return False
    roman = _ROMAN_LIKE_RE.fullmatch(s)
    if roman and _ROMAN_RE.fullmatch(roman.group(1).upper()):
        return False
    return True


def _is_tagged_source(text: str) -> bool:
    """Câu có thẻ do docx_text tạo: mở đầu bằng <1> và đúng dãy <1></1><2></2>…"""
    found = [m.group(0) for m in TAG_RE.finditer(text)]
    expected = [tag for n in range(1, len(found) // 2 + 1) for tag in ('<%d>' % n, '</%d>' % n)]
    return text.startswith('<1>') and found == expected


# ── Bộ đệm ─────────────────────────────────────────────────────────────────

def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cache_get(key):
    with _cache_lock:
        value = _cache.get(key)
        if value is not None:
            _cache.move_to_end(key)
        return value


def _cache_put(key, value):
    with _cache_lock:
        _cache[key] = value
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)


# ── Gọi dịch vụ ────────────────────────────────────────────────────────────

def _call_with_timeout(func):
    """deep_translator không đặt timeout nên chạy trong luồng daemon."""
    box = {}

    def target():
        try:
            box['value'] = func()
        except BaseException as exc:  # chuyển lỗi về luồng gọi
            box['error'] = exc

    worker = threading.Thread(target=target, daemon=True)
    worker.start()
    worker.join(_TIMEOUT)
    if worker.is_alive():
        raise TimeoutError('Dịch vụ dịch không phản hồi')
    if 'error' in box:
        raise box['error']
    return box.get('value')


class _Run:
    """Trạng thái chung của một lần translate_texts."""

    def __init__(self, src, tgt):
        self.src = src
        self.tgt = tgt
        self.lock = threading.Lock()
        self.failures = 0
        self.open = False
        self.google_ok = False
        self.network_error = False
        self.mymemory_off = False

    def google(self, text):
        """('ok', chuỗi) | ('bad', None) | ('net', None) | ('open', None)."""
        for attempt in range(len(_RETRY_DELAYS) + 1):
            if self.open:
                return 'open', None
            try:
                result = _call_with_timeout(
                    lambda: GoogleTranslator(source=self.src, target=self.tgt).translate(text))
            except _CONTENT_ERRORS:
                return 'bad', None
            except Exception:
                self.network_error = True
                if attempt == len(_RETRY_DELAYS):
                    break
                if not self.open:
                    _sleep(_RETRY_DELAYS[attempt])
                continue
            if not isinstance(result, str) or not result.strip():
                return 'bad', None
            return 'ok', result
        return 'net', None

    def google_lines(self, lines):
        """Bản dịch từng dòng (None = hỏng); lệch dòng thì chia đôi."""
        status, result = self.google('\n'.join(lines))
        if status == 'ok':
            parts = [p.strip() for p in result.strip().split('\n')]
            if len(parts) == len(lines) and all(parts):
                self.google_ok = True
                return parts
            status = 'bad'
        if status == 'bad' and len(lines) > 1:
            half = len(lines) // 2
            return self.google_lines(lines[:half]) + self.google_lines(lines[half:])
        return [None] * len(lines)

    def record(self, got_any):
        with self.lock:
            if got_any:
                self.failures = 0
                return
            self.failures += 1
            if self.failures >= _BREAKER_LIMIT:
                self.open = True

    def mymemory(self, text):
        if self.src == 'auto' or len(text) >= 500 or self.mymemory_off or MyMemoryTranslator is None:
            return None
        try:
            result = _call_with_timeout(
                lambda: MyMemoryTranslator(source=_MYMEMORY_CODES[self.src],
                                           target=_MYMEMORY_CODES[self.tgt]).translate(text))
        except _CONTENT_ERRORS:
            return None
        except Exception:
            self.network_error = True
            self.mymemory_off = True
            return None
        if not isinstance(result, str) or not result.strip():
            return None
        upper = result.strip().upper()
        if upper.startswith(_MYMEMORY_ERRORS):
            if upper.startswith('MYMEMORY WARNING'):
                self.mymemory_off = True
            return None
        return result.strip()

    def group_job(self, lines):
        results = self.google_lines(lines)
        self.record(any(r is not None for r in results))
        return [r if r is not None else self.mymemory(line) for line, r in zip(lines, results)]

    def long_job(self, text):
        pieces = []
        got_any = False
        for chunk, joiner in _split_long(text, self.tgt):
            result = self.google_lines([chunk])[0]
            if result is None:
                self.record(got_any)
                return [None]
            got_any = True
            pieces.append(result + joiner)
        self.record(got_any)
        return [''.join(pieces)]


# ── Chia câu ───────────────────────────────────────────────────────────────

_SENTENCE_RE = re.compile(r'(?<=[.!?])(?=\s)|(?<=[。！？])')


def _too_big(text):
    return len(text) > _MAX_CHARS or len(quote_plus(text)) > _MAX_BYTES


def _cut_point(text):
    """Vị trí cắt mảnh đầu của một câu quá dài."""
    end = min(len(text), _MAX_CHARS)
    while end > 1 and len(quote_plus(text[:end])) > _MAX_BYTES:
        end = int(end * 0.9)
    for match in reversed(list(_SENTENCE_RE.finditer(text[:end + 1]))):
        if 0 < match.start() <= end:
            return match.start()
    for i in range(end, 0, -1):
        if i < len(text) and text[i].isspace():
            return i
    for tag in TAG_RE.finditer(text):
        if tag.start() < end < tag.end():
            return tag.start() or tag.end()
    return end


def _split_long(text, tgt):
    """[(mảnh, chuỗi nối phía sau)]."""
    chunks = []
    rest = text
    while _too_big(rest):
        cut = _cut_point(rest)
        head = rest[:cut].rstrip()
        tail = rest[cut:].lstrip()
        joiner = rest[len(head):len(rest) - len(tail)]
        if not joiner and tgt not in _NO_SPACE_TARGETS:
            joiner = ' '
        chunks.append((head, joiner))
        rest = tail
    if rest:
        chunks.append((rest, ''))
    return chunks


def _group(lines):
    groups = []
    current, chars, size = [], 0, 0
    for line in lines:
        encoded = len(quote_plus(line))
        if current and (len(current) >= _MAX_LINES or chars + 1 + len(line) > _MAX_CHARS
                        or size + 3 + encoded > _MAX_BYTES):
            groups.append(current)
            current, chars, size = [], 0, 0
        chars += len(line) + (1 if current else 0)
        size += encoded + (3 if current else 0)
        current.append(line)
    if current:
        groups.append(current)
    return groups


def translate_texts(texts, src: str = 'auto', tgt: str = 'vi') -> TranslateResult:
    if not DEEP_TRANSLATOR_AVAILABLE:
        raise TranslateError('Thiếu thư viện deep-translator, hãy chạy lại START.cmd')
    if src not in LANGUAGE_CODES or tgt not in LANGUAGE_CODES or tgt == 'auto':
        raise ValueError('Ngôn ngữ không được hỗ trợ')

    translations = {}
    pending = OrderedDict()     # chuỗi gửi đi -> các câu gốc
    for text in dict.fromkeys((t or '').strip() for t in texts):
        if not text:
            continue
        if src == tgt or not should_translate(text):
            translations[text] = text
            continue
        cached = _cache_get((src, tgt, text))
        if cached is not None:
            translations[text] = cached
            continue
        pending.setdefault(' '.join(text.splitlines()), []).append(text)

    failed = []
    run = _Run(src, tgt)
    if pending:
        long_lines = [line for line in pending if _too_big(line)]
        groups = _group([line for line in pending if not _too_big(line)])
        with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
            jobs = [(group, pool.submit(run.group_job, group)) for group in groups]
            jobs += [([line], pool.submit(run.long_job, line)) for line in long_lines]
            for lines, job in jobs:
                for line, result in zip(lines, job.result()):
                    for original in pending[line]:
                        if result is None:
                            failed.append(original)
                            continue
                        value = normalize_tags(result) if _is_tagged_source(original) else result
                        translations[original] = value
                        _cache_put((src, tgt, original), value)

    return TranslateResult(translations, failed, run.network_error and not run.google_ok)
