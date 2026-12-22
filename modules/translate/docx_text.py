"""
Đọc và ghi chữ của tài liệu Word thẳng trong gói zip bằng lxml.

Chỉ part có chữ thay đổi mới được ghi lại; mọi entry khác (ảnh, macro, style...)
giữ nguyên nội dung. Đơn vị dịch (Unit) là một đoạn chữ liền mạch trong một
w:p; phần chữ khác định dạng trong cùng unit được đánh dấu bằng thẻ <n>…</n>.
"""
from __future__ import annotations

import io
import re
import zipfile

from lxml import etree

_W_NS = (
    'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
    'http://purl.oclc.org/ooxml/wordprocessingml/main',
)
_M_NS = (
    'http://schemas.openxmlformats.org/officeDocument/2006/math',
    'http://purl.oclc.org/ooxml/officeDocument/math',
)
_MC_NS = ('http://schemas.openxmlformats.org/markup-compatibility/2006',)
_W15_NS = 'http://schemas.microsoft.com/office/word/2012/wordml'
_XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'

_MAX_PART_SIZE = 300 * 1024 * 1024

_COMPUTED_FIELDS = frozenset(
    '= PAGE NUMPAGES SECTIONPAGES SECTION SEQ PAGEREF NOTEREF DATE TIME CREATEDATE '
    'SAVEDATE PRINTDATE EDITTIME NUMWORDS NUMCHARS REVNUM FILENAME FILESIZE AUTHOR '
    'LASTSAVEDBY USERNAME USERINITIALS USERADDRESS MERGEFIELD MERGEREC MERGESEQ '
    'FORMTEXT FORMCHECKBOX FORMDROPDOWN EQ SYMBOL LISTNUM AUTONUM AUTONUMLGL '
    'AUTONUMOUT'.split()
)

_HARD_BREAKS = frozenset(('tab', 'br', 'cr', 'ptab'))
_SKIP = frozenset(('pPr', 'rPr', 'sectPr', 'del', 'moveFrom', 'delText', 'delInstrText'))
_ENTER = frozenset(('r', 'ins', 'moveTo', 'smartTag', 'customXml', 'dir', 'bdo', 'sdtContent'))
_VISIBLE_ANCHORS = frozenset((
    'drawing', 'pict', 'object', 'footnoteReference', 'endnoteReference',
    'footnoteRef', 'endnoteRef', 'sym', 'noBreakHyphen', 'ruby', 'contentPart',
))
_SEPARATOR_NOTES = frozenset(('separator', 'continuationSeparator', 'continuationNotice'))

TAG_RE = re.compile(r'[<＜〈]\s*([/／]?)\s*(\d+)\s*[>＞〉]')
_INVALID_XML_RE = re.compile('[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')
# Chữ viết không dùng dấu cách giữa các từ: Thái, Lào, Khmer, Kana, Hán.
_NO_SPACE_RE = re.compile(
    '[\u0e00-\u0eff\u1780-\u17ff\u3040-\u30ff\u31f0-\u31ff'
    '\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f\U00020000-\U0003ffff]'
)


class DocxError(ValueError):
    """Tệp không đọc được như tài liệu Word; thông báo tiếng Việt."""


def has_tags(s: str) -> bool:
    return bool(TAG_RE.search(s or ''))


def strip_tags(s: str) -> str:
    return TAG_RE.sub('', s or '')


def normalize_tags(s: str) -> str:
    def repl(m):
        return '<%s%d>' % ('/' if m.group(1) else '', int(m.group(2)))
    return TAG_RE.sub(repl, s or '')


def _split_tag(el):
    tag = el.tag
    if tag[0] == '{':
        ns, _, local = tag[1:].partition('}')
        return ns, local
    return '', tag


def _is_w(el, *names) -> bool:
    if not isinstance(el.tag, str):
        return False
    ns, local = _split_tag(el)
    return ns in _W_NS and local in names


def _is_mc(el, name) -> bool:
    if not isinstance(el.tag, str):
        return False
    ns, local = _split_tag(el)
    return ns in _MC_NS and local == name


def _w_attr(el, name):
    for ns in _W_NS:
        value = el.get('{%s}%s' % (ns, name))
        if value is not None:
            return value
    return None


def _w_child(el, name):
    for child in el:
        if _is_w(child, name):
            return child
    return None


def _branches(ac):
    """(nhánh được trích, các nhánh còn lại) của một mc:AlternateContent."""
    choices = [c for c in ac if _is_mc(c, 'Choice')]
    fallbacks = [c for c in ac if _is_mc(c, 'Fallback')]
    ordered = choices + fallbacks
    if not ordered:
        return None, []
    return ordered[0], ordered[1:]


def _has_direct_text(el) -> bool:
    for child in el:
        if not isinstance(child.tag, str) or _is_w(child, 'txbxContent', 'del', 'moveFrom'):
            continue
        if _is_w(child, 't'):
            return True
        if _is_mc(child, 'AlternateContent'):
            chosen, _ = _branches(child)
            if chosen is not None and _has_direct_text(chosen):
                return True
            continue
        if _has_direct_text(child):
            return True
    return False


def _canon(el):
    ns, local = _split_tag(el)
    is_w = ns in _W_NS
    if is_w and local in ('lang', 'noProof'):
        return None
    attrs = dict(el.attrib)
    if is_w and local == 'rFonts':
        for key in list(attrs):
            if key.rsplit('}', 1)[-1] == 'hint':
                del attrs[key]
    children = tuple(
        c for c in (_canon(child) for child in el if isinstance(child.tag, str)) if c is not None
    )
    if is_w and local == 'rFonts' and not attrs and not children:
        return None
    return (el.tag, tuple(sorted(attrs.items())), children)


def _run_format(t):
    run = t.getparent()
    rpr = _w_child(run, 'rPr') if run is not None else None
    if rpr is None:
        return ()
    canon = _canon(rpr)
    return canon[2] if canon is not None else ()


def _field_name(instr: str) -> str:
    instr = (instr or '').strip()
    if instr.startswith('='):
        return '='
    parts = instr.split()
    return parts[0].upper() if parts else ''


def _valid_field_chars(root):
    """Các fldChar ghép được cặp begin/end trong một mạch văn."""
    valid = set()
    stack = []

    def walk(el):
        for child in el:
            if not isinstance(child.tag, str) or _is_w(child, 'del', 'moveFrom', 'txbxContent'):
                continue
            if _is_mc(child, 'AlternateContent'):
                chosen, _ = _branches(child)
                if chosen is not None:
                    walk(chosen)
                continue
            if _is_w(child, 'fldChar'):
                kind = _w_attr(child, 'fldCharType')
                if kind == 'begin':
                    stack.append([child])
                elif kind == 'separate' and stack:
                    stack[-1].append(child)
                elif kind == 'end' and stack:
                    valid.update(stack.pop())
                    valid.add(child)
                continue
            walk(child)

    walk(root)
    return valid


class _Field:
    def __init__(self):
        self.instr = []
        self.in_code = True
        self.computed = False

    def resolve(self):
        self.computed = _field_name(''.join(self.instr)) in _COMPUTED_FIELDS


class _Stream:
    """Một mạch văn: thân, header, footnote hoặc khung chữ."""

    def __init__(self, root):
        self.valid = _valid_field_chars(root)
        self.fields = []

    def hides_text(self) -> bool:
        if not self.fields:
            return False
        return any(f.in_code for f in self.fields) or self.fields[-1].computed


class _Span:
    def __init__(self, key):
        self.key = key
        self.nodes = []
        self.text = ''
        self.lead = self.core = self.trail = ''

    def split(self):
        stripped = self.text.strip()
        if not stripped:
            self.lead, self.core, self.trail = self.text, '', ''
            return
        start = len(self.text) - len(self.text.lstrip())
        self.lead = self.text[:start]
        self.core = stripped
        self.trail = self.text[start + len(stripped):]


class Unit:
    def __init__(self, part: str, spans: list):
        self.id = None
        self.part = part
        self.spans = spans
        cores = [i for i, s in enumerate(spans) if s.core]
        first, last = cores[0], cores[-1]
        self.lead = ''.join(s.text for s in spans[:first]) + spans[first].lead
        self.trail = spans[last].trail + ''.join(s.text for s in spans[last + 1:])

        plain = []
        tagged = []
        for number, idx in enumerate(cores, 1):
            span = spans[idx]
            if number > 1:
                glue = self._glue(cores[number - 2], idx)
                plain.append(glue)
                tagged.append(glue)
            plain.append(span.core)
            tagged.append('<%d>%s</%d>' % (number, span.core, number))
        self.plain = ''.join(plain)
        self.tagged = len(cores) > 1 and not has_tags(self.plain)
        self.text = ''.join(tagged) if self.tagged else self.plain

    def _glue(self, left: int, right: int) -> str:
        middle = ''.join(s.text for s in self.spans[left + 1:right])
        return self.spans[left].trail + middle + self.spans[right].lead


class _Paragraph:
    def __init__(self):
        self.spans = []
        self.broken = False
        self.units = []
        self.pending = []

    def add_text(self, node, key, text):
        if not self.spans or self.broken or self.spans[-1].key != key:
            self.spans.append(_Span(key))
            self.broken = False
        span = self.spans[-1]
        span.nodes.append(node)
        span.text += text

    def flush(self, part):
        spans, self.spans = self.spans, []
        self.broken = False
        for span in spans:
            span.split()
        if any(s.core for s in spans):
            self.units.append(Unit(part, spans))


class _Extractor:
    def __init__(self):
        self.units = []
        self.groups = []        # (unit chính, unit gương) theo từng AlternateContent
        self.mirror = None      # danh sách đang nhận unit gương
        self.part = ''

    # ── Cấp khối ────────────────────────────────────────────────────────────

    def stream(self, root):
        self.block(root, _Stream(root))

    def block(self, el, stream):
        for child in el:
            if not isinstance(child.tag, str) or _is_w(child, 'del', 'moveFrom'):
                continue
            if _is_w(child, 'p'):
                self.paragraph(child, stream)
            elif _is_w(child, 'txbxContent'):
                self.stream(child)
            elif _is_mc(child, 'AlternateContent'):
                chosen, others = _branches(child)
                self.alternate(chosen, others, lambda branch: self.block(branch, stream),
                               lambda branch: self.block(branch, _Stream(branch)))
            else:
                self.block(child, stream)

    def alternate(self, chosen, others, walk_chosen, walk_other):
        if chosen is None:
            return
        if self.mirror is not None:
            walk_chosen(chosen)
            for branch in others:
                walk_other(branch)
            return
        start = len(self.units)
        walk_chosen(chosen)
        primary = self.units[start:]
        mirrors = []
        self.mirror = mirrors
        try:
            for branch in others:
                walk_other(branch)
        finally:
            self.mirror = None
        if mirrors:
            self.groups.append((primary, mirrors))

    # ── Trong đoạn ──────────────────────────────────────────────────────────

    def paragraph(self, el, stream):
        para = _Paragraph()
        self.inline(el, stream, para, (None, None, None))
        para.flush(self.part)
        target = self.units if self.mirror is None else self.mirror
        target.extend(para.units)
        for kind, payload in para.pending:
            if kind == 'txbx':
                self.stream(payload)
            else:
                chosen, others = payload
                self.alternate(chosen, others, self.anchored, self.anchored)

    def anchored(self, branch):
        """Đi tìm khung chữ trong một nhánh không có chữ trực tiếp."""
        found = []
        self.find_textboxes(branch, found)
        for kind, payload in found:
            if kind == 'txbx':
                self.stream(payload)
            else:
                chosen, others = payload
                self.alternate(chosen, others, self.anchored, self.anchored)

    def find_textboxes(self, el, out):
        for child in el:
            if not isinstance(child.tag, str) or _is_w(child, 'del', 'moveFrom'):
                continue
            if _is_w(child, 'txbxContent'):
                out.append(('txbx', child))
            elif _is_mc(child, 'AlternateContent'):
                out.append(('ac', _branches(child)))
            else:
                self.find_textboxes(child, out)

    def inline(self, el, stream, para, context):
        for child in el:
            if not isinstance(child.tag, str):
                continue
            ns, local = _split_tag(child)
            if ns in _W_NS:
                self.inline_w(child, local, stream, para, context)
            elif ns in _MC_NS and local == 'AlternateContent':
                chosen, others = _branches(child)
                if chosen is None:
                    continue
                if _has_direct_text(chosen):
                    self.inline(chosen, stream, para, context)
                else:
                    para.broken = True
                    para.pending.append(('ac', (chosen, others)))
            else:
                if ns in _M_NS and local in ('oMath', 'oMathPara'):
                    para.broken = True
                self.find_textboxes(child, para.pending)

    def inline_w(self, el, local, stream, para, context):
        hyperlink, sdt, simple = context
        if local == 't':
            if stream.hides_text():
                return
            text = el.text or ''
            if el.get(_XML_SPACE) != 'preserve':
                text = text.strip(' \t\r\n')
            text = text.replace('\r', ' ').replace('\n', ' ').replace('\t', ' ')
            field = simple if simple is not None else (stream.fields[-1] if stream.fields else None)
            para.add_text(el, (_run_format(el), hyperlink, sdt, field), text)
        elif local in _HARD_BREAKS:
            para.flush(self.part)
        elif local == 'fldChar':
            self.field_char(el, stream, para)
        elif local == 'instrText':
            if stream.fields and stream.fields[-1].in_code:
                stream.fields[-1].instr.append(el.text or '')
        elif local in _SKIP:
            return
        elif local == 'fldSimple':
            if _field_name(_w_attr(el, 'instr')) in _COMPUTED_FIELDS:
                para.flush(self.part)
            else:
                self.inline(el, stream, para, (hyperlink, sdt, el))
        elif local == 'hyperlink':
            self.inline(el, stream, para, (el, sdt, simple))
        elif local == 'sdt':
            content = _w_child(el, 'sdtContent')
            if content is not None:
                self.inline(content, stream, para, (hyperlink, el, simple))
        elif local in _ENTER:
            self.inline(el, stream, para, context)
        elif local == 'txbxContent':
            para.pending.append(('txbx', el))
        else:
            if local in _VISIBLE_ANCHORS:
                para.broken = True
            self.find_textboxes(el, para.pending)

    def field_char(self, el, stream, para):
        if el not in stream.valid:
            return
        kind = _w_attr(el, 'fldCharType')
        if kind == 'begin':
            stream.fields.append(_Field())
        elif not stream.fields:
            return
        elif kind == 'separate':
            field = stream.fields[-1]
            field.resolve()
            field.in_code = False
            if field.computed:
                para.flush(self.part)
        elif kind == 'end':
            field = stream.fields.pop()
            field.resolve()
            if field.computed:
                para.flush(self.part)


# ── Ghi bản dịch ───────────────────────────────────────────────────────────

def _clean(text: str) -> str:
    text = re.sub(r'[\r\n\t\v\f]', ' ', text or '')
    return _INVALID_XML_RE.sub('', text).strip()


def _drop_fragments(translation: str, plain: str, count: int) -> str:
    """Bỏ thẻ khỏi bản dịch có thẻ hỏng, kèm mảnh còn lại của thẻ bị đứt.

    Chỉ tìm mảnh của số n khi đúng một nửa cặp thẻ n còn nguyên; mỗi số bỏ
    tối đa một mảnh, để không ăn nhầm phép so sánh như "< 3".
    """
    opened, closed = set(), set()
    for m in TAG_RE.finditer(translation):
        (closed if m.group(1) else opened).add(int(m.group(2)))
    text = strip_tags(translation)
    if not opened and not closed:
        return text
    for n in range(1, count + 1):
        if n in opened and n not in closed:
            patterns = [r'[<＜〈]\s*[/／]\s*0*%d(?!\d)' % n]
            if not any(c in plain for c in '>＞〉'):
                patterns.append(r'[/／]\s*0*%d\s*[>＞〉]' % n)
        elif n in closed and n not in opened and not any(c in plain for c in '<＜〈'):
            patterns = [r'[<＜〈]\s*0*%d(?!\d)' % n]
        else:
            continue
        for pattern in patterns:
            text, found = re.subn(pattern, '', text, count=1)
            if found:
                break
    return text


def _parse_tags(text: str, count: int):
    """Chữ của từng span nếu thẻ đúng dãy <1></1>…<n></n>, ngược lại None."""
    matches = list(TAG_RE.finditer(text))
    if len(matches) != 2 * count:
        return None
    for i, m in enumerate(matches):
        if bool(m.group(1)) != bool(i % 2) or int(m.group(2)) != i // 2 + 1:
            return None
    chunks = []
    for i in range(count):
        opening, closing = matches[2 * i], matches[2 * i + 1]
        following = matches[2 * i + 2].start() if i + 1 < count else len(text)
        chunk = text[opening.end():closing.start()] + text[closing.end():following]
        if i == 0:
            chunk = text[:opening.start()] + chunk
        chunks.append(chunk)
    return chunks


def _plan_writes(unit: Unit, translation: str):
    """Danh sách (span, chữ mới) cho một unit; rỗng nếu không đổi gì."""
    if not translation or translation == unit.text:
        return []
    cores = [s for s in unit.spans if s.core]

    chunks = _parse_tags(translation, len(cores)) if unit.tagged else None
    if chunks is not None:
        if not any(c.strip() for c in chunks):
            return []
        writes = []
        for i, span in enumerate(cores):
            body = chunks[i].strip()
            tail = span.trail
            if i + 1 < len(cores):
                following = cores[i + 1]
                left, right = unit.spans.index(span), unit.spans.index(following)
                spaced = chunks[i] != chunks[i].rstrip() or chunks[i + 1] != chunks[i + 1].lstrip()
                if (spaced and not unit._glue(left, right)
                        and (_NO_SPACE_RE.match(span.core[-1]) or _NO_SPACE_RE.match(following.core[0]))):
                    tail += ' '
            writes.append((span, span.lead + body + tail))
        return writes

    if unit.tagged:
        sentence = _drop_fragments(translation, unit.plain, len(cores))
    elif has_tags(unit.plain):
        sentence = translation
    else:
        sentence = strip_tags(translation)
    sentence = sentence.strip()
    if not sentence:
        return []
    if len(cores) == 1:
        # Span trắng giữ nguyên (vd. đường kẻ điền tay bằng dấu cách gạch chân).
        return [(cores[0], cores[0].lead + sentence + cores[0].trail)]
    longest = max(cores, key=lambda s: len(s.core))
    return [(s, unit.lead + sentence + unit.trail if s is longest else '') for s in unit.spans]


def _drop_data_binding(node):
    for ancestor in node.iterancestors():
        if not _is_w(ancestor, 'sdt'):
            continue
        props = _w_child(ancestor, 'sdtPr')
        if props is None:
            continue
        for child in list(props):
            if not isinstance(child.tag, str):
                continue
            ns, local = _split_tag(child)
            if local == 'dataBinding' and (ns in _W_NS or ns == _W15_NS):
                props.remove(child)


def _set_text(node, text):
    node.text = text
    node.set(_XML_SPACE, 'preserve')
    _drop_data_binding(node)


def _write_unit(unit: Unit, translation: str) -> bool:
    writes = _plan_writes(unit, translation)
    for span, text in writes:
        for i, node in enumerate(span.nodes):
            _set_text(node, text if i == 0 else '')
    return bool(writes)


# ── Gói tài liệu ───────────────────────────────────────────────────────────

_PART_KINDS = (
    ('wordprocessingml.header+xml', 0),
    ('wordprocessingml.footer+xml', 2),
    ('wordprocessingml.footnotes+xml', 3),
    ('wordprocessingml.endnotes+xml', 4),
)
_MAIN_TYPES = (
    'document.main+xml', 'document.macroEnabled.main+xml',
    'template.main+xml', 'template.macroEnabledTemplate.main+xml',
)
_ZIP_METHODS = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA)
_BROKEN = 'Tệp không phải Word hợp lệ hoặc đã hỏng'


def _natural_key(name: str):
    return [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', name.lower())]


class DocxPackage:
    def __init__(self, data: bytes):
        self._data = data
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(data))
        except Exception as exc:
            raise DocxError(_BROKEN) from exc
        for info in self._zip.infolist():
            if info.flag_bits & 0x1:
                raise DocxError('Tệp có phần được mã hoá, hãy bỏ mật khẩu rồi thử lại')
            if info.compress_type not in _ZIP_METHODS:
                raise DocxError('Tệp dùng kiểu nén không được hỗ trợ')

        names = {n.lower(): n for n in self._zip.namelist()}
        if '[content_types].xml' not in names:
            raise DocxError(_BROKEN)

        parts = []
        self.is_macro = False
        has_main = False
        for override in self._parse(names['[content_types].xml']).getroot():
            if not isinstance(override.tag, str) or _split_tag(override)[1] != 'Override':
                continue
            content_type = override.get('ContentType', '')
            name = names.get(override.get('PartName', '').lstrip('/').lower())
            if name is None or 'glossary' in name.lower().split('/')[:-1]:
                continue
            word = 'wordprocessingml' in content_type or 'ms-word' in content_type
            if word and content_type.endswith(_MAIN_TYPES):
                has_main = True
                self.is_macro = self.is_macro or 'macroEnabled' in content_type
                parts.append((1, _natural_key(name), name))
                continue
            for suffix, order in _PART_KINDS:
                if content_type.endswith(suffix):
                    parts.append((order, _natural_key(name), name))
        if not has_main:
            raise DocxError('Tệp không phải tài liệu Word')

        self._trees = {}
        self._changed = set()
        extractor = _Extractor()
        for order, _, name in sorted(parts):
            if name in self._trees:
                continue
            tree = self._trees[name] = self._parse(name)
            root = tree.getroot()
            extractor.part = name
            if order >= 3:
                for note in root:
                    if (_is_w(note, 'footnote', 'endnote')
                            and _w_attr(note, 'type') not in _SEPARATOR_NOTES):
                        extractor.stream(note)
            else:
                extractor.stream(root)

        self.units = extractor.units
        for index, unit in enumerate(self.units):
            unit.id = index
        self._mirrors = self._link_mirrors(extractor.groups)

    def _link_mirrors(self, groups):
        anywhere = {}
        for unit in self.units:
            anywhere.setdefault(unit.plain, unit)
        links = {}
        for primary, mirrors in groups:
            local = {}
            for unit in primary:
                local.setdefault(unit.plain, []).append(unit)
            seen = {}
            for mirror in mirrors:
                same = local.get(mirror.plain)
                if same:
                    position = seen.get(mirror.plain, 0)
                    seen[mirror.plain] = position + 1
                    target = same[position % len(same)]
                else:
                    target = anywhere.get(mirror.plain)
                if target is not None:
                    links.setdefault(target.id, []).append(mirror)
        return links

    def _read(self, entry) -> bytes:
        try:
            return self._zip.read(entry)
        except Exception as exc:
            raise DocxError(_BROKEN) from exc

    def _parse(self, name: str):
        if self._zip.getinfo(name).file_size > _MAX_PART_SIZE:
            raise DocxError('Tài liệu quá lớn để xử lý')
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        try:
            tree = etree.fromstring(self._read(name), parser).getroottree()
        except (etree.XMLSyntaxError, ValueError) as exc:
            raise DocxError(_BROKEN) from exc
        if tree.docinfo.doctype or tree.docinfo.internalDTD is not None:
            raise DocxError('Tài liệu chứa khai báo DOCTYPE không được phép')
        return tree

    def apply(self, translations: dict) -> int:
        """Ghi bản dịch theo id unit; trả số unit thực sự đổi."""
        changed = 0
        for unit in self.units:
            if unit.id not in translations:
                continue
            text = _clean(translations[unit.id])
            if not _write_unit(unit, text):
                continue
            changed += 1
            self._changed.add(unit.part)
            for mirror in self._mirrors.get(unit.id, ()):
                if _write_unit(mirror, text):
                    self._changed.add(mirror.part)
        return changed

    def to_bytes(self) -> bytes:
        if not self._changed:
            return self._data
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as target:
            for info in self._zip.infolist():
                if info.filename in self._changed:
                    content = etree.tostring(self._trees[info.filename], xml_declaration=True,
                                             encoding='UTF-8', standalone=True)
                else:
                    content = self._read(info)
                copy = zipfile.ZipInfo(info.filename, info.date_time)
                copy.compress_type = info.compress_type
                copy.external_attr = info.external_attr
                copy.create_system = info.create_system
                copy.comment = info.comment
                target.writestr(copy, content)
        return out.getvalue()


def _squash(s: str) -> str:
    return ' '.join((s or '').split())


def resolve_items(units, items) -> dict:
    """Ghép danh sách (id | None, orig | None, text) vào các unit."""
    by_id = {}
    by_orig = {}
    for item_id, orig, text in items:
        text = text or ''
        if item_id is not None:
            by_id[item_id] = (orig, text)
        if orig is not None and text.strip():
            by_orig[_squash(orig)] = text

    result = {}
    for unit in units:
        keys = (_squash(unit.text), _squash(unit.plain))
        if unit.id in by_id:
            orig, text = by_id[unit.id]
            if orig is None or _squash(orig) in keys:
                result[unit.id] = text
                continue
        for key in keys:
            if key in by_orig:
                result[unit.id] = by_orig[key]
                break
    return result
