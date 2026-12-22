"""Đọc/ghi chữ Word trong gói zip (modules/translate/docx_text.py): TC1-TC18."""
from __future__ import annotations

import io
import re
import zipfile

import docx
import pytest
from lxml import etree

from modules.translate.docx_text import DocxError, DocxPackage, resolve_items

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
_NS = (
    f'xmlns:w="{W}" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"'
)
_CT = 'application/vnd.openxmlformats-officedocument.wordprocessingml.'
_DOCM_MAIN = 'application/vnd.ms-word.document.macroEnabled.main+xml'


def _part(tag, inner):
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:{tag} {_NS}>{inner}</w:{tag}>')


def make_docx(body, headers=(), footers=(), footnotes=None, endnotes=None,
              macro=False, extra=None):
    """Gói .docx tối thiểu dựng từ XML thô."""
    parts = {'word/document.xml': (_part('document', f'<w:body>{body}</w:body>'),
                                   _DOCM_MAIN if macro else _CT + 'document.main+xml')}
    for i, inner in enumerate(headers, 1):
        parts[f'word/header{i}.xml'] = (_part('hdr', inner), _CT + 'header+xml')
    for i, inner in enumerate(footers, 1):
        parts[f'word/footer{i}.xml'] = (_part('ftr', inner), _CT + 'footer+xml')
    if footnotes is not None:
        parts['word/footnotes.xml'] = (_part('footnotes', footnotes), _CT + 'footnotes+xml')
    if endnotes is not None:
        parts['word/endnotes.xml'] = (_part('endnotes', endnotes), _CT + 'endnotes+xml')
    overrides = ''.join(f'<Override PartName="/{n}" ContentType="{ct}"/>'
                        for n, (_, ct) in parts.items())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',
                   '<?xml version="1.0" encoding="UTF-8"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   f'{overrides}</Types>')
        z.writestr('_rels/.rels',
                   '<?xml version="1.0" encoding="UTF-8"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        for name, (xml, _) in parts.items():
            z.writestr(name, xml.encode('utf-8'))
        for name, content in (extra or {}).items():
            z.writestr(name, content)
    return buf.getvalue()


def r(text, rpr=''):
    rpr = f'<w:rPr>{rpr}</w:rPr>' if rpr else ''
    return f'<w:r>{rpr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def p(*inner):
    return '<w:p>' + ''.join(inner) + '</w:p>'


def fc(kind):
    return f'<w:r><w:fldChar w:fldCharType="{kind}"/></w:r>'


def instr(text):
    return f'<w:r><w:instrText xml:space="preserve">{text}</w:instrText></w:r>'


def fld(code, result):
    return fc('begin') + instr(code) + fc('separate') + r(result) + fc('end')


def entries(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def root_of(data, name='word/document.xml'):
    return etree.fromstring(entries(data)[name])


def xp(el, path):
    return el.xpath(path, namespaces={'w': W, 'mc': 'http://schemas.openxmlformats.org/markup-compatibility/2006'})


def texts_of(data, name='word/document.xml'):
    return [t.text or '' for t in xp(root_of(data, name), './/w:t')]


def translate(data, fn=lambda u: 'VI ' + u.text):
    pkg = DocxPackage(data)
    pkg.apply({u.id: fn(u) for u in pkg.units})
    return pkg.to_bytes()


def plains(pkg):
    return [u.plain for u in pkg.units]


BOLD = '<w:b/>'
ITALIC = '<w:i/>'
DRAWING = '<w:r><w:drawing><wp:inline><a:graphic/></wp:inline></w:drawing></w:r>'


def test_tc01_anh_inline_giu_nguyen_vi_tri():
    data = make_docx(p(r('Before picture '), DRAWING, r(' after picture')))
    pkg = DocxPackage(data)
    assert len(pkg.units) == 1
    unit = pkg.units[0]
    assert unit.tagged
    pkg.apply({unit.id: '<1>Trước ảnh</1> <2>sau ảnh</2>'})
    para = xp(root_of(pkg.to_bytes()), './/w:p')[0]
    order = []
    for el in para.iter(f'{{{W}}}t', f'{{{W}}}drawing'):
        order.append(el.text if el.tag == f'{{{W}}}t' else 'ANH')
    assert order == ['Trước ảnh ', 'ANH', ' sau ảnh']


@pytest.mark.parametrize('footer', [
    p(r('Trang '), fld(' PAGE ', '3'), r(' / '), fld(' NUMPAGES ', '12')),
    p(r('Trang '), '<w:fldSimple w:instr=" PAGE ">' + r('3') + '</w:fldSimple>', r(' / '),
      '<w:fldSimple w:instr=" NUMPAGES ">' + r('12') + '</w:fldSimple>'),
], ids=['fldChar', 'fldSimple'])
def test_tc02_truong_trang_khong_bi_trich(footer):
    data = make_docx(p(r('Body')), footers=[footer])
    pkg = DocxPackage(data)
    assert plains(pkg) == ['Body', 'Trang', '/']
    pkg.apply({pkg.units[1].id: 'Page'})
    out = pkg.to_bytes()
    assert texts_of(out, 'word/footer1.xml') == ['Page ', '3', ' / ', '12']
    before, after = root_of(data, 'word/footer1.xml'), root_of(out, 'word/footer1.xml')
    for path in ('.//w:fldChar', './/w:instrText', './/w:fldSimple'):
        assert [etree.tostring(e) for e in xp(before, path)] == [etree.tostring(e) for e in xp(after, path)]


def test_tc03_the_giu_dinh_dang_va_khoang_trang():
    data = make_docx(p(r('This is '), r('very bold', BOLD), r(' and '), r('italic', ITALIC), r(' text.')))
    pkg = DocxPackage(data)
    unit = pkg.units[0]
    assert unit.tagged
    assert unit.text == '<1>This is</1> <2>very bold</2> <3>and</3> <4>italic</4> <5>text.</5>'
    pkg.apply({0: '<1>Đây là</1> <2>rất đậm</2> <3>và</3> <4>nghiêng</4> <5>chữ.</5>'})
    out = pkg.to_bytes()
    runs = xp(root_of(out), './/w:r')
    got = [(''.join(xp(x, './w:t/text()')), [etree.QName(c).localname for c in xp(x, './w:rPr/*')]) for x in runs]
    assert got == [('Đây là ', []), ('rất đậm', ['b']), (' và ', []), ('nghiêng', ['i']), (' chữ.', [])]


def test_tc04_hyperlink_thay_mot_lan():
    link = '<w:hyperlink r:id="rId9">' + r('our site') + '</w:hyperlink>'
    data = make_docx(p(r('Visit '), link, r(' today')))
    pkg = DocxPackage(data)
    assert len(pkg.units) == 1
    pkg.apply({0: '<1>Ghé</1> <2>trang của chúng tôi</2> <3>hôm nay</3>'})
    out = pkg.to_bytes()
    assert ''.join(texts_of(out)) == 'Ghé trang của chúng tôi hôm nay'
    links = xp(root_of(out), './/w:hyperlink')
    assert len(links) == 1
    assert xp(links[0], './/w:t/text()') == ['trang của chúng tôi']
    assert links[0].get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id') == 'rId9'


def test_tc05_footnote_endnote():
    ref = '<w:r><w:footnoteReference w:id="1"/></w:r>'
    sep = ('<w:footnote w:type="separator" w:id="-1">' + p(r('SEP')) + '</w:footnote>'
           '<w:footnote w:type="continuationSeparator" w:id="0">' + p(r('CONT')) + '</w:footnote>')
    data = make_docx(
        p(r('Claim'), ref, r(' continues')),
        footnotes=sep + '<w:footnote w:id="1">' + p(r('Foot note body')) + '</w:footnote>',
        endnotes='<w:endnote w:type="separator" w:id="-1">' + p(r('ESEP')) + '</w:endnote>'
                 '<w:endnote w:id="1">' + p(r('End note body')) + '</w:endnote>')
    pkg = DocxPackage(data)
    assert plains(pkg) == ['Claim continues', 'Foot note body', 'End note body']
    pkg.apply({0: '<1>Luận điểm</1> <2>tiếp</2>', 1: 'Cước chú', 2: 'Hậu chú'})
    out = pkg.to_bytes()
    para = xp(root_of(out), './/w:p')[0]
    kinds = [etree.QName(x[-1]).localname for x in xp(para, './w:r')]
    assert kinds == ['t', 'footnoteReference', 't']
    assert texts_of(out, 'word/footnotes.xml') == ['SEP', 'CONT', 'Cước chú']
    assert texts_of(out, 'word/endnotes.xml') == ['ESEP', 'Hậu chú']


def test_tc06_bang_long_sdt_header_footer_o_gop():
    doc = docx.Document()
    section = doc.sections[0]
    section.different_first_page_header_footer = True
    doc.settings.odd_and_even_pages_header_footer = True
    for part, text in ((section.header, 'Head default'), (section.first_page_header, 'Head first'),
                       (section.even_page_header, 'Head even'), (section.footer, 'Foot default'),
                       (section.first_page_footer, 'Foot first'), (section.even_page_footer, 'Foot even')):
        part.paragraphs[0].text = text
    outer = doc.add_table(rows=2, cols=2)
    merged = outer.cell(0, 0).merge(outer.cell(0, 1))
    merged.text = 'Merged cell'
    inner = outer.cell(1, 0).add_table(rows=1, cols=1)
    inner.cell(0, 0).text = 'Nested cell'
    body = doc.element.body
    for xml in (f'<w:sdt {_NS}><w:sdtContent>' + p(r('Block control')) + '</w:sdtContent></w:sdt>',
                f'<w:p {_NS}>' + r('Name: ') + '<w:sdt><w:sdtPr/><w:sdtContent>' + r('inline control')
                + '</w:sdtContent></w:sdt></w:p>'):
        body.insert(0, etree.fromstring(xml))
    buf = io.BytesIO()
    doc.save(buf)

    pkg = DocxPackage(buf.getvalue())
    got = sorted(plains(pkg))
    assert got == sorted(['Head default', 'Head first', 'Head even', 'Foot default', 'Foot first',
                          'Foot even', 'Merged cell', 'Nested cell', 'Block control',
                          'Name: inline control'])

    def fn(u):
        return '<1>Tên:</1> <2>ô nội dòng</2>' if u.tagged else 'VI ' + u.plain

    pkg.apply({u.id: fn(u) for u in pkg.units})
    again = sorted(plains(DocxPackage(pkg.to_bytes())))
    assert again == sorted(['VI ' + x for x in got if x != 'Name: inline control'] + ['Tên: ô nội dòng'])


def test_tc07_textbox_alternate_content():
    box = lambda: '<w:txbxContent>' + p(r('Inside box')) + '</w:txbxContent>'
    ac = ('<w:r><mc:AlternateContent>'
          '<mc:Choice Requires="wps"><w:drawing><wps:txbx>' + box() + '</wps:txbx></w:drawing></mc:Choice>'
          '<mc:Fallback><w:pict><v:textbox>' + box() + '</v:textbox></w:pict></mc:Fallback>'
          '</mc:AlternateContent></w:r>')
    data = make_docx(p(r('Parent text'), ac))
    pkg = DocxPackage(data)
    assert plains(pkg) == ['Parent text', 'Inside box']
    assert pkg.apply({1: 'Trong khung'}) == 1
    out = pkg.to_bytes()
    assert texts_of(out) == ['Parent text', 'Trong khung', 'Trong khung']


def test_tc08_toc_nhieu_doan():
    def entry(title, page, first=False):
        head = (fc('begin') + instr(' TOC \\o "1-3" \\h ') + fc('separate')) if first else ''
        link = ('<w:hyperlink w:anchor="_Toc1">' + r(title) + '<w:r><w:tab/></w:r>'
                + fld(' PAGEREF _Toc1 \\h ', page) + '</w:hyperlink>')
        return p(head, link)

    data = make_docx(entry('Introduction', '1', True) + entry('Results', '7') + p(fc('end')) + p(r('After')))
    pkg = DocxPackage(data)
    assert plains(pkg) == ['Introduction', 'Results', 'After']
    out = translate(data)
    assert texts_of(out) == ['VI Introduction', '1', 'VI Results', '7', 'VI After']
    assert len(xp(root_of(data), './/w:fldChar')) == len(xp(root_of(out), './/w:fldChar')) == 9


def test_tc09_tab_br_tach_unit_va_vung_bi_bo_qua():
    body = p(r('Left'), '<w:r><w:tab/></w:r>', r('Middle'), '<w:r><w:br/></w:r>', r('Right'),
             '<w:del w:id="1"><w:r><w:delText>gone</w:delText></w:r><w:r><w:t>gone too</w:t></w:r></w:del>',
             '<w:moveFrom w:id="2">' + r('moved away') + '</w:moveFrom>',
             instr('stray code'),
             '<m:oMath><m:r><m:t>x=y</m:t></m:r></m:oMath>')
    data = make_docx(body)
    assert plains(DocxPackage(data)) == ['Left', 'Middle', 'Right']
    out = translate(data)
    para = xp(root_of(out), './/w:p')[0]
    seq = []
    for el in para.iter():
        name = etree.QName(el).localname
        if name in ('tab', 'br'):
            seq.append(name)
        elif name in ('t', 'delText', 'instrText'):
            seq.append(el.text)
    assert seq == ['VI Left', 'tab', 'VI Middle', 'br', 'VI Right', 'gone', 'gone too', 'moved away',
                   'stray code', 'x=y']


def test_tc10_run_chi_khac_lang_noproof_hint_gop_mot_span():
    data = make_docx(p(
        r('Hel', '<w:lang w:val="en-US"/>'),
        r('lo ', '<w:noProof/>'),
        r('wor', '<w:rFonts w:hint="eastAsia"/>'),
        r('ld')))
    pkg = DocxPackage(data)
    assert len(pkg.units) == 1
    assert not pkg.units[0].tagged
    assert pkg.units[0].text == 'Hello world'


def _three_spans():
    return make_docx(p(r('aa '), r('the longest part', BOLD), r(' cc')))


def test_tc11_the_long_leo_va_full_width():
    pkg = DocxPackage(_three_spans())
    pkg.apply({0: '< 1 >A</ 1> ＜2＞B＜／2＞ <3 >C< / 3>'})
    out = pkg.to_bytes()
    assert texts_of(out) == ['A ', 'B', ' C']


@pytest.mark.parametrize('bad', [
    '<2>B</2> <1>A</1> <3>C</3>',
    '<1>A</1> <2>B</2>',
    '<1>A</1> <1>B</1> <2>C</2> <3>D</3>',
    'A B C',
    '<1>A <2>B</2></1> <3>C</3>',
    '<1>A</1> <2>B</2> <3>C</3> <4>D</4>',
    '<1>A</1> <2>B</2> <3>C</3',
], ids=['dao', 'thieu', 'trung', 'bi-xoa', 'long', 'thua', 'do'])
def test_tc11_the_hong_vao_span_dai_nhat(bad):
    pkg = DocxPackage(_three_spans())
    assert pkg.apply({0: bad}) == 1
    out = pkg.to_bytes()
    got = texts_of(out)
    assert got[0] == '' and got[2] == ''
    assert got[1]
    assert sorted(re.sub(r'[^A-D]', '', got[1])) == sorted(re.sub(r'[^A-D]', '', bad))  # không mất chữ
    for name, content in entries(out).items():
        if name.endswith('.xml'):
            assert not re.search(r'&lt;\s*[/／]?\s*\d|[/／]\s*\d+\s*&gt;|[＜〈]', content.decode('utf-8')), name


def test_tc12_cau_goc_co_san_the():
    data = make_docx(p(r('Use &lt;1&gt; here '), r('now', BOLD)))
    pkg = DocxPackage(data)
    unit = pkg.units[0]
    assert unit.tagged is False
    assert unit.text == 'Use <1> here now'
    assert pkg.to_bytes() == data
    pkg.apply({0: 'Dùng <1> ở đây ngay'})
    assert ''.join(texts_of(pkg.to_bytes())) == 'Dùng <1> ở đây ngay'


def test_tc13_h2o_khong_bi_tach():
    data = make_docx(p(r('H'), r('2', '<w:vertAlign w:val="subscript"/>'), r('O')))
    pkg = DocxPackage(data)
    assert pkg.units[0].text == '<1>H</1><2>2</2><3>O</3>'
    pkg.apply({0: '<1>H </1> <2>2</2> <3> O</3>'})
    out = pkg.to_bytes()
    assert ''.join(texts_of(out)) == 'H2O'


def test_tc13_tieng_nhat_giu_dau_cach_cua_ban_dich():
    data = make_docx(p(r('日本'), r('語', BOLD), r('です')))
    pkg = DocxPackage(data)
    pkg.apply({0: '<1>The</1> <2>Japanese</2> <3>language</3>'})
    assert ''.join(texts_of(pkg.to_bytes())) == 'The Japanese language'


def test_tc14_docm_giu_vba_tung_byte():
    vba = bytes(range(256)) * 40
    data = make_docx(p(r('Macro document')), macro=True, extra={'word/vbaProject.bin': vba})
    pkg = DocxPackage(data)
    assert pkg.is_macro
    pkg.apply({0: 'Tài liệu macro'})
    out = pkg.to_bytes()
    assert entries(out)['word/vbaProject.bin'] == vba
    assert not DocxPackage(make_docx(p(r('x y')))).is_macro


def test_tc15_entry_khac_giu_nguyen_tung_byte():
    data = make_docx(p(r('Body text')), headers=[p(r('Head text'))], footers=[p(r('Foot text'))],
                     extra={'word/media/image1.png': b'\x89PNG-fake', 'customXml/item1.xml': b'<a   x="1"/>'})
    pkg = DocxPackage(data)
    body = next(u for u in pkg.units if u.plain == 'Body text')
    pkg.apply({body.id: 'Thân bài'})
    before, after = entries(data), entries(pkg.to_bytes())
    assert list(before) == list(after)
    assert [n for n in before if before[n] != after[n]] == ['word/document.xml']


def test_tc15_khong_doi_thi_tra_dung_file_vao():
    data = make_docx(p(r('One '), r('two', BOLD)) + p(r('Three')))
    for fn in (lambda u: u.text, lambda u: '', lambda u: '   \n '):
        pkg = DocxPackage(data)
        assert pkg.apply({u.id: fn(u) for u in pkg.units}) == 0
        assert pkg.to_bytes() == data


def test_tc16_ky_tu_dieu_khien_va_surrogate():
    pkg = DocxPackage(make_docx(p(r('Hello there'))))
    pkg.apply({0: 'Xin\nchào\x0bbạn\x00 nhé\ud800\ufffe\r'})
    out = pkg.to_bytes()
    assert texts_of(out) == ['Xin chào bạn nhé']


def test_tc17_fldchar_thieu_end_khong_mat_chu():
    data = make_docx(p(r('Start'), fc('begin'), instr(' PAGE '), r('kept')) + p(r('Later text'))
                     + p(fc('end'), fc('end'), r('Tail')))
    got = ' '.join(plains(DocxPackage(data)))
    assert 'Later text' not in got  # cặp begin/end hợp lệ: nằm trong mã lệnh
    lone = make_docx(p(r('Start '), fc('begin'), instr(' PAGE '), r('kept')) + p(r('Later text'))
                     + p(r('Tail'), '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'))
    assert plains(DocxPackage(lone)) == ['Start kept', 'Later text', 'Tail']


def test_tc17_data_binding():
    def sdt(text):
        return ('<w:sdt><w:sdtPr><w:dataBinding w:xpath="/a" w:storeItemID="{1}"/>'
                '<w15:dataBinding w:xpath="/a"/></w:sdtPr><w:sdtContent>' + p(r(text))
                + '</w:sdtContent></w:sdt>')

    pkg = DocxPackage(make_docx(sdt('Translated one') + sdt('Untouched one')))
    pkg.apply({0: 'Đã dịch'})
    controls = xp(root_of(pkg.to_bytes()), './/w:sdt')
    assert [len(xp(c, './w:sdtPr/*')) for c in controls] == [0, 2]


def test_tc18_mo_lai_bang_python_docx():
    data = make_docx(p(r('Title '), r('bold', BOLD), DRAWING) + p(r('Plain line')),
                     headers=[p(r('Head'))], footnotes='<w:footnote w:id="1">' + p(r('Note')) + '</w:footnote>')
    out = translate(data, lambda u: 'Bản dịch ' + str(u.id))
    assert docx.Document(io.BytesIO(out)).paragraphs[1].text.startswith('Bản dịch')

    doc = docx.Document()
    doc.add_heading('Heading here', level=1)
    doc.add_paragraph('Body here')
    buf = io.BytesIO()
    doc.save(buf)
    again = docx.Document(io.BytesIO(translate(buf.getvalue())))
    assert [x.text for x in again.paragraphs] == ['VI Heading here', 'VI Body here']
    assert again.paragraphs[0].style.name == 'Heading 1'


@pytest.mark.parametrize('data', [b'plain text', b'PK\x03\x04broken'], ids=['chu', 'zip-hong'])
def test_tu_choi_tep_hong(data):
    with pytest.raises(DocxError):
        DocxPackage(data)


def test_tu_choi_doctype_va_khong_phai_word():
    bomb = make_docx(p(r('x')))
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(bomb)) as src, zipfile.ZipFile(out, 'w') as dst:
        for info in src.infolist():
            content = src.read(info)
            if info.filename == 'word/document.xml':
                content = content.replace(b'?>', b'?><!DOCTYPE d [<!ENTITY a "b">]>', 1)
            dst.writestr(info.filename, content)
    with pytest.raises(DocxError):
        DocxPackage(out.getvalue())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('[Content_Types].xml',
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
    with pytest.raises(DocxError):
        DocxPackage(buf.getvalue())


def test_resolve_items_theo_id_va_orig():
    pkg = DocxPackage(make_docx(p(r('Alpha one')) + p(r('Beta two'))))
    assert resolve_items(pkg.units, [(0, None, 'A'), (99, None, 'Z')]) == {0: 'A'}
    assert resolve_items(pkg.units, [(0, 'Beta   two', 'B')]) == {1: 'B'}
    assert resolve_items(pkg.units, [(0, 'nothing', 'X')]) == {}
    assert resolve_items(pkg.units, [(0, None, 'first'), (0, None, 'last')]) == {0: 'last'}


# ── Vòng 2: mảnh thẻ dở (V1-V3) ─────────────────────────────────────────────

def _written(translation):
    pkg = DocxPackage(make_docx(p(r('Load '), r('under 2 kW', BOLD), r(' passes'))))
    assert pkg.apply({0: translation}) == 1
    return texts_of(pkg.to_bytes())


@pytest.mark.parametrize('middle', ['< 2 kW', '<2 kW', '< 3 kW', 'đạt /1> mức'])
def test_v1_the_hop_le_khong_quet_manh(middle):
    assert _written(f'<1>Tải</1> <2>{middle}</2> <3>đạt</3>') == ['Tải ', middle, ' đạt']


@pytest.mark.parametrize('sentence', [
    'Tổn thất < 3 % là đạt', 'Tải < 2 kW và < 1 kVA', 'Tỉ số 1/2 > 0 và x/3> 1',
])
def test_v2_xoa_het_the_giu_nguyen_dau_so_sanh(sentence):
    assert _written(sentence) == ['', sentence, '']


@pytest.mark.parametrize('broken,kept', [
    ('<1>A</1> <2>B</2> <3>C</3', 'A B C'),
    ('<1>A</1> <2>B</2> <3>C /3>', 'A B C'),
    ('<1>A</1> <2 B</2> <3>C</3>', 'A B C'),
    ('<1>A</1 <2>B</2> <3>C</3>', 'A B C'),
], ids=['dong-thieu-ngoac', 'dong-thieu-mo', 'mo-thieu-ngoac', 'dong-giua'])
def test_v3_the_hong_khong_lot_manh(broken, kept):
    got = _written(broken)
    assert got[0] == '' and got[2] == ''
    assert ' '.join(got[1].split()) == kept


def test_v3_the_hong_van_giu_so_sanh_cua_the_con_du():
    # thẻ 2 còn đủ mở/đóng nên "< 2 kW" không phải mảnh thẻ
    got = _written('<1>Tải</1> <2>< 2 kW</2> <3>đạt')
    assert ' '.join(got[1].split()) == 'Tải < 2 kW đạt'


def test_v3_moi_so_bo_toi_da_mot_manh():
    got = _written('<1>A</1> <2>B</2> <3>C</3 và </3')
    assert got[1].count('</3') == 1
