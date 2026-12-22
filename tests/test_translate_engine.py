"""Engine dịch (modules/translate/engine.py): TC19-TC27. Không gọi mạng."""
from __future__ import annotations

import threading
import time
from urllib.parse import quote_plus

import pytest

from modules.translate import engine


class Fake:
    """Thay GoogleTranslator: mỗi dòng 'x' thành 'VI:x'."""

    def __init__(self):
        self.calls = []
        self.instances = 0
        self.lock = threading.Lock()
        self.active = self.peak = 0
        self.behaviour = None
        self.delay = 0

    def factory(self, source, target):
        fake = self
        with self.lock:
            self.instances += 1

        class _Translator:
            def translate(self, text):
                with fake.lock:
                    fake.calls.append(text)
                    fake.active += 1
                    fake.peak = max(fake.peak, fake.active)
                try:
                    if fake.delay:
                        time.sleep(fake.delay)
                    if fake.behaviour:
                        return fake.behaviour(text)
                    return '\n'.join('VI:' + line for line in text.split('\n'))
                finally:
                    with fake.lock:
                        fake.active -= 1

        return _Translator()


class FakeMyMemory:
    def __init__(self):
        self.pairs = []
        self.texts = []
        self.reply = lambda text: 'MM:' + text

    def factory(self, source, target):
        self.pairs.append((source, target))
        memory = self

        class _Translator:
            def translate(self, text):
                memory.texts.append(text)
                return memory.reply(text)

        return _Translator()


@pytest.fixture
def env(monkeypatch):
    google, memory, sleeps = Fake(), FakeMyMemory(), []
    monkeypatch.setattr(engine, 'GoogleTranslator', google.factory)
    monkeypatch.setattr(engine, 'MyMemoryTranslator', memory.factory)
    monkeypatch.setattr(engine, 'DEEP_TRANSLATOR_AVAILABLE', True)
    monkeypatch.setattr(engine, '_sleep', sleeps.append)
    engine.clear_cache()
    yield google, memory, sleeps
    engine.clear_cache()


def _down(text):
    raise ConnectionError('offline')


def test_tc19_khu_trung_va_bo_dem(env):
    google, _, _ = env
    result = engine.translate_texts(['Hello', ' Hello ', '100 kWh', '', 'World'], 'en', 'vi')
    assert google.calls == ['Hello\nWorld']
    assert result.translations == {'Hello': 'VI:Hello', 'World': 'VI:World', '100 kWh': '100 kWh'}
    assert result.failed == [] and result.network is False
    again = engine.translate_texts(['World', 'Hello'], 'en', 'vi')
    assert len(google.calls) == 1
    assert again.translations == {'World': 'VI:World', 'Hello': 'VI:Hello'}
    engine.translate_texts(['Hello'], 'en', 'fr')
    assert len(google.calls) == 2


def test_tc19_bo_dem_loai_muc_cu(env):
    google, _, _ = env
    assert engine._CACHE_MAX == 20000
    for i in range(20001):
        engine._cache_put(('en', 'vi', f'word number {i} x'), 'v')
    assert len(engine._cache) == 20000
    assert ('en', 'vi', 'word number 0 x') not in engine._cache
    assert ('en', 'vi', 'word number 1 x') in engine._cache
    engine.translate_texts(['word number 0 x'], 'en', 'vi')
    assert len(google.calls) == 1


def test_tc19_cung_ngon_ngu_khong_goi_mang(env):
    google, _, _ = env
    assert engine.translate_texts(['Hello'], 'vi', 'vi').translations == {'Hello': 'Hello'}
    assert google.calls == []


@pytest.mark.parametrize('texts', [
    [f'short line {i} here' for i in range(100)],
    [f'line {i} ' + 'abcde ' * 60 for i in range(40)],
    [f'{i}番目の文章です' + 'これは長い日本語の文章です' * 14 for i in range(60)],
    [f'{i} ' + 'ệ' * 700 for i in range(12)],
], ids=['nhieu-cau', 'dai-ky-tu', 'nhat', 'nhieu-byte'])
def test_tc20_gioi_han_nhom_va_dong_thoi(env, texts):
    google, _, _ = env
    google.delay = 0.02
    result = engine.translate_texts(texts, 'auto', 'vi')
    assert not result.failed and len(result.translations) == len(texts)
    for call in google.calls:
        assert len(call.split('\n')) <= 15
        assert len(call) <= 1500
        assert len(quote_plus(call)) <= 8000
    assert google.peak <= 4
    assert google.instances == len(google.calls)


@pytest.mark.parametrize('count,chars_ok', [(15, 1), (16, 2)])
def test_tc20_nguong_15_cau(env, count, chars_ok):
    google, _, _ = env
    engine.translate_texts([f'item number {i} ok' for i in range(count)], 'en', 'vi')
    assert len(google.calls) == chars_ok


@pytest.mark.parametrize('second,calls', [(749, 1), (750, 2)], ids=['dung-1500', '1501'])
def test_tc20_nguong_1500_ky_tu(env, second, calls):
    google, _, _ = env
    engine.translate_texts(['a ' * 375, ('b ' * 400)[:second] + 'b'], 'en', 'vi')
    assert len(google.calls) == calls


def test_tc21_lech_dong_thi_chia_doi(env):
    google, _, _ = env

    def merge(text):
        lines = ['VI:' + x for x in text.split('\n')]
        return ' '.join(lines) if len(lines) > 2 else '\n'.join(lines)

    google.behaviour = merge
    texts = [f'sentence {i} here' for i in range(15)]
    result = engine.translate_texts(texts, 'en', 'vi')
    assert result.translations == {t: 'VI:' + t for t in texts}
    assert not result.failed


def test_tc21_mot_cau_khong_tra_ve_thi_chi_cau_do_hong(env):
    google, _, _ = env

    def drop(text):
        return '\n'.join('' if 'poison' in x else 'VI:' + x for x in text.split('\n'))

    google.behaviour = drop
    result = engine.translate_texts(['good one', 'poison line', 'good two'], 'auto', 'vi')
    assert result.failed == ['poison line']
    assert result.translations == {'good one': 'VI:good one', 'good two': 'VI:good two'}
    assert result.network is False


def test_tc22_thu_lai_voi_backoff(env):
    google, _, sleeps = env
    attempts = []

    def flaky(text):
        attempts.append(1)
        if len(attempts) < 3:
            raise ConnectionError('blip')
        return 'Xin chào'

    google.behaviour = flaky
    result = engine.translate_texts(['Hello'], 'en', 'vi')
    assert result.translations == {'Hello': 'Xin chào'}
    assert sleeps == [1, 2]
    assert result.network is False


def test_tc22_qua_thoi_gian_cho_la_loi_mang(env, monkeypatch):
    google, _, _ = env
    monkeypatch.setattr(engine, '_TIMEOUT', 0.01)
    google.delay = 0.2
    result = engine.translate_texts(['Hello'], 'auto', 'vi')
    assert result.failed == ['Hello'] and result.network is True


def test_tc23_mat_mang_ngat_mach(env):
    google, memory, _ = env
    google.behaviour = _down
    texts = [f'sentence number {i} goes here' for i in range(600)]
    result = engine.translate_texts(texts, 'auto', 'vi')
    assert sorted(result.failed) == sorted(texts)
    assert result.translations == {}
    assert len(google.calls) <= 30
    assert memory.texts == []
    assert result.network is True
    google.behaviour = None
    assert not engine.translate_texts(texts[:3], 'auto', 'vi').failed  # không đệm câu hỏng


def test_tc24_mymemory_du_phong(env):
    google, memory, _ = env
    google.behaviour = _down
    result = engine.translate_texts(['Hello'], 'en', 'vi')
    assert memory.pairs == [('en-US', 'vi-VN')]
    assert result.translations == {'Hello': 'MM:Hello'} and not result.failed


@pytest.mark.parametrize('reply', [
    'MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS', 'INVALID LANGUAGE PAIR',
    'QUERY LENGTH LIMIT EXCEEDED', 'PLEASE SELECT TWO DISTINCT LANGUAGES', '', None,
])
def test_tc24_mymemory_tra_loi_thi_hong(env, reply):
    google, memory, _ = env
    google.behaviour = _down
    memory.reply = lambda text: reply
    result = engine.translate_texts(['Hello'], 'en', 'vi')
    assert result.failed == ['Hello'] and result.translations == {}


@pytest.mark.parametrize('length,sent', [(499, True), (500, False)])
def test_tc24_nguong_500_ky_tu(env, length, sent):
    google, memory, _ = env
    google.behaviour = _down
    text = ('word ' * 100)[:length - 1] + 'x'
    assert len(text) == length
    engine.translate_texts([text], 'en', 'vi')
    assert (text in memory.texts) is sent


def test_tc25_cau_dai_cat_va_ghep_du(env):
    google, _, _ = env
    google.behaviour = lambda text: text.upper()
    text = ' '.join(f'This is <1>sentence</1> number {i} of the text.' for i in range(150))[:6000].strip()
    assert len(text) > 5900
    result = engine.translate_texts([text], 'en', 'vi')
    assert not result.failed
    assert result.translations[text] == text.upper()
    assert len(google.calls) >= 4
    for call in google.calls:
        assert len(call) <= 1500
        assert call.endswith('.') or call is google.calls[-1]


@pytest.mark.parametrize('pad', range(1488, 1503))
def test_tc25_khong_cat_doi_the(env, pad):
    google, _, _ = env
    google.behaviour = lambda text: text
    text = 'a' * pad + '<12>' + 'b' * 100 + '</12>'
    engine.translate_texts([text], 'en', 'vi')
    for call in google.calls:
        assert call.count('<') == call.count('>'), call[-20:]


def test_tc25_cjk_ghep_khong_them_dau_cach(env):
    google, _, _ = env
    google.behaviour = lambda text: text
    text = 'これは文章です。' * 400
    result = engine.translate_texts([text], 'ja', 'zh-CN')
    assert result.translations[text] == text


def test_tc26_tra_y_nguyen_la_thanh_cong(env):
    google, _, _ = env
    google.behaviour = lambda text: text
    result = engine.translate_texts(['Polytee'], 'en', 'vi')
    assert result.translations == {'Polytee': 'Polytee'} and result.failed == []


@pytest.mark.parametrize('text', ['civil', 'mild', 'Hello world', 'Báo cáo tài chính',
                                  'Revenue increased by 25% in 2026', 'bar', 'Min'])
def test_tc27_can_dich(text):
    assert engine.should_translate(text) is True


@pytest.mark.parametrize('text', [
    'kWh', '(kWh)', '100 kVA', 'kVAr', 'MWh', 'm³/h', 'TOE', 'XIV.', 'iv)', '<1>100</1> <2>kWh</2>',
    '12345', '1,000,000', '2026/09/09', '10:30:00', '100%', '$500.50', '50 km/h', '100m', '25°C',
    '---', '...', '/', 'II.', 'A.', 'https://example.com/a', 'a@b.com', '', '  '])
def test_tc27_khong_dich(text):
    assert engine.should_translate(text) is False


@pytest.mark.parametrize('src,tgt', [('xx', 'vi'), ('en', 'auto'), ('en', 'xx')])
def test_ngon_ngu_la_bi_tu_choi(env, src, tgt):
    with pytest.raises(ValueError):
        engine.translate_texts(['Hello'], src, tgt)


def test_thieu_thu_vien(env, monkeypatch):
    monkeypatch.setattr(engine, 'DEEP_TRANSLATOR_AVAILABLE', False)
    with pytest.raises(engine.TranslateError):
        engine.translate_texts(['Hello'], 'en', 'vi')


# ── Vòng 2: normalize_tags chỉ cho câu có thẻ do ta tạo (V6) ─────────────────

@pytest.mark.parametrize('source,reply', [
    ('x < 5 > y is ok', 'x < 5 > y ổn'),
    ('Keep < 1 > as is', 'Giữ < 1 > như cũ'),
    ('Use <1> here now', 'Dùng < 1 > ở đây'),
    ('<2>swapped</2> <1>order</1>', '< 2 >đảo</ 2 > < 1 >thứ tự</ 1 >'),
], ids=['so-sanh', 'the-giua-cau', 'the-le', 'sai-day'])
def test_v6_khong_phai_cau_co_the_thi_giu_nguyen(env, source, reply):
    google, _, _ = env
    google.behaviour = lambda text: reply
    assert engine.translate_texts([source], 'en', 'vi').translations == {source: reply}


def test_v6_cau_co_the_van_duoc_chuan_hoa(env):
    google, _, _ = env
    google.behaviour = lambda text: '< 1 >một</ 1 > ＜2＞hai＜／2＞'
    source = '<1>one</1> <2>two</2>'
    result = engine.translate_texts([source], 'en', 'vi')
    assert result.translations == {source: '<1>một</1> <2>hai</2>'}
