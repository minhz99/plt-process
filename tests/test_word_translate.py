"""API dịch Word (/api/translate) và trang: TC14, TC28-TC35, TC39, TC40. Không gọi mạng."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from urllib.parse import quote

import docx
import pytest

from app import app
from modules.translate import engine
from modules.translate import translate_api as ta
from tests.test_translate_docx_text import BOLD, entries, make_docx, p, r

ROOT = Path(__file__).resolve().parents[1]
DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
DOCM_MIME = 'application/vnd.ms-word.document.macroEnabled.12'
OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'


class Google:
    behaviour = None

    def __init__(self, source, target):
        pass

    def translate(self, text):
        if Google.behaviour:
            return Google.behaviour(text)
        return '\n'.join('VI:' + x for x in text.split('\n'))


def _down(text):
    raise ConnectionError('offline')


def _partial(text):
    return '\n'.join('' if 'poison' in x else 'VI:' + x for x in text.split('\n'))


@pytest.fixture(autouse=True)
def fake_engine(monkeypatch):
    Google.behaviour = None
    monkeypatch.setattr(engine, 'GoogleTranslator', Google)
    monkeypatch.setattr(engine, 'MyMemoryTranslator', None)
    monkeypatch.setattr(engine, 'DEEP_TRANSLATOR_AVAILABLE', True)
    monkeypatch.setattr(engine, '_sleep', lambda s: None)
    engine.clear_cache()
    yield
    engine.clear_cache()
    Google.behaviour = None


@pytest.fixture
def client():
    return app.test_client()


def sample():
    return make_docx(p(r('Financial Summary')) + p(r('Cell data')) + p(r('Cell data')) + p(r('100 kWh')))


def post(client, url, data=None, name='sample.docx', **form):
    body = {'file': (io.BytesIO(data if data is not None else sample()), name), **form}
    return client.post('/api/translate/' + url, data=body, content_type='multipart/form-data')


def apply(client, translations, data=None, name='sample.docx'):
    return post(client, 'apply', data, name, translations=json.dumps(translations))


def body_texts(data):
    return [x.text for x in docx.Document(io.BytesIO(data)).paragraphs]


def test_tc28_extract(client):
    resp = post(client, 'extract', make_docx(p(r('One '), r('two', BOLD)) + p(r('Twice')) + p(r('Twice'))
                                             + p(r('100 kWh'))))
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['filename'] == 'sample.docx' and data['total_segments'] == 4
    for seg in data['segments']:
        assert set(seg) == {'id', 'text', 'count', 'translatable', 'translated', 'tagged'}
    assert [s['id'] for s in data['segments']] == [0, 1, 2, 3]
    assert data['segments'][0]['tagged'] is True
    assert data['segments'][0]['text'] == '<1>One</1> <2>two</2>'
    assert [s['count'] for s in data['segments']] == [1, 2, 2, 1]
    assert data['segments'][3]['translatable'] is False
    assert data['segments'][3]['translated'] == '100 kWh'


def suggest(client, **body):
    return client.post('/api/translate/suggest', json=body)


def test_tc29_suggest_thanh_cong_va_hong_mot_phan(client):
    Google.behaviour = _partial
    resp = suggest(client, texts=['good', 'poison text', '100 kWh', '   ', 'fine'], src_lang='en', tgt_lang='vi')
    assert resp.status_code == 200
    assert resp.get_json() == {'translations': ['VI:good', '', '100 kWh', '', 'VI:fine'], 'failed': [1]}


@pytest.mark.parametrize('behaviour,network', [(_down, True), (lambda t: '', False)], ids=['mang', 'rong'])
def test_tc29_suggest_hong_het(client, behaviour, network):
    Google.behaviour = behaviour
    resp = suggest(client, texts=['good', '100 kWh'], src_lang='auto', tgt_lang='vi')
    assert resp.status_code == 502
    data = resp.get_json()
    assert data['error'] and data['network'] is network and data['failed'] == [0]


def test_tc29_suggest_thieu_thu_vien(client, monkeypatch):
    monkeypatch.setattr(engine, 'DEEP_TRANSLATOR_AVAILABLE', False)
    resp = suggest(client, texts=['good'])
    assert resp.status_code == 502 and resp.get_json()['network'] is True


@pytest.mark.parametrize('body', [
    {'texts': ['a b'], 'src_lang': 'xx'},
    {'texts': ['a b'], 'tgt_lang': 'auto'},
    {'texts': ['a b'], 'tgt_lang': 5},
    {'texts': 'hello'},
    {'texts': []},
    {'texts': ['a', 1]},
    {},
], ids=['src-la', 'dich-auto', 'tgt-so', 'chuoi', 'rong', 'phan-tu-so', 'thieu'])
def test_tc30_suggest_tu_choi(client, body):
    resp = suggest(client, **body)
    assert resp.status_code == 400 and resp.get_json()['error']


@pytest.mark.parametrize('raw', ['[1]', '"x"', 'null', 'not json'])
def test_tc30_suggest_body_khong_phai_object(client, raw):
    resp = client.post('/api/translate/suggest', data=raw, content_type='application/json')
    assert resp.status_code == 400


@pytest.mark.parametrize('form', [{'src_lang': 'xx'}, {'tgt_lang': 'auto'}])
def test_tc30_auto_tu_choi_ngon_ngu(client, form):
    assert post(client, 'auto', **form).status_code == 400


def test_tc31_auto_thanh_cong_va_stats(client):
    resp = post(client, 'auto', src_lang='en', tgt_lang='vi')
    assert resp.status_code == 200 and resp.mimetype == DOCX_MIME
    assert json.loads(resp.headers['X-Translate-Stats']) == {
        'total_segments': 4, 'unique_segments': 3, 'failed_segments': 0}
    assert 'X-Translate-Stats' in resp.headers['Access-Control-Expose-Headers']
    assert body_texts(resp.data) == ['VI:Financial Summary', 'VI:Cell data', 'VI:Cell data', '100 kWh']


def test_tc31_auto_hong_mot_phan(client):
    Google.behaviour = _partial
    data = make_docx(p(r('good text')) + p(r('poison text')) + p(r('poison text')))
    resp = post(client, 'auto', data)
    assert resp.status_code == 200
    assert json.loads(resp.headers['X-Translate-Stats'])['failed_segments'] == 2
    assert body_texts(resp.data) == ['VI:good text', 'poison text', 'poison text']


def test_tc31_auto_hong_het_khong_tra_file(client):
    Google.behaviour = _down
    resp = post(client, 'auto')
    assert resp.status_code == 502 and resp.is_json and resp.get_json()['error']
    assert 'Content-Disposition' not in resp.headers


def test_tc31_auto_tai_lieu_khong_chu(client):
    assert post(client, 'auto', make_docx(p())).status_code == 400


def test_tc32_apply_list_dict_va_orig(client):
    resp = apply(client, [{'id': 0, 'text': 'Tóm tắt'}])
    assert body_texts(resp.data) == ['Tóm tắt', 'Cell data', 'Cell data', '100 kWh']
    assert json.loads(resp.headers['X-Translate-Stats']) == {'total_segments': 4, 'applied_segments': 1}
    resp = apply(client, {'1': 'Ô dữ liệu'})
    assert body_texts(resp.data)[1] == 'Ô dữ liệu'
    # id lệch nhưng orig đúng -> tra theo orig
    resp = apply(client, [{'id': 0, 'orig': 'Cell data', 'text': 'Ô'}])
    assert body_texts(resp.data) == ['Financial Summary', 'Ô', 'Ô', '100 kWh']
    resp = apply(client, [{'orig': 'Financial   Summary', 'text': 'Tổng kết'}])
    assert body_texts(resp.data)[0] == 'Tổng kết'


def test_tc32_apply_khong_khop_giu_cau_goc(client):
    data = sample()
    resp = apply(client, [{'id': 0, 'orig': 'something else', 'text': 'Sai'}, {'id': 77, 'text': 'x'},
                          {'id': 1, 'text': None}], data)
    assert resp.status_code == 200 and resp.data == data


@pytest.mark.parametrize('raw', [
    '"abc"', '5', '[1]', '[{"id":"abc","text":"x"}]', '[{"id":0,"text":5}]', '[{"id":true,"text":"x"}]',
    '[{"text":"x"}]', '[{"id":1.5,"text":"x"}]', '[{"orig":5,"text":"x"}]', '{bad', ''])
def test_tc33_apply_du_lieu_sai(client, raw):
    resp = post(client, 'apply', translations=raw)
    assert resp.status_code == 400 and resp.get_json()['error']


def _xlsx():
    openpyxl = pytest.importorskip('openpyxl')
    buf = io.BytesIO()
    openpyxl.Workbook().save(buf)
    return buf.getvalue()


@pytest.mark.parametrize('url', ['extract', 'auto', 'apply'])
@pytest.mark.parametrize('kind,name', [('zip', 'a.docx'), ('xlsx', 'a.docx'), ('text', 'a.docx'),
                                       ('text', 'a.docm'), ('text', 'a.txt')])
def test_tc33_tep_sai(client, url, kind, name):
    data = {'zip': b'PK\x03\x04garbage', 'xlsx': _xlsx() if kind == 'xlsx' else b'', 'text': b'just text'}[kind]
    resp = post(client, url, data, name, translations='[]')
    assert resp.status_code == 400 and resp.get_json()['error']


def test_tc33_thieu_tep(client):
    assert client.post('/api/translate/extract', data={}).status_code == 400


def test_tc33_tep_co_mat_khau(client, monkeypatch):
    monkeypatch.setattr(ta, 'convert_legacy_to_modern_bytes',
                        lambda *a: pytest.fail('không được chuyển đổi tệp mã hoá'))
    data = OLE + b'\0' * 100 + 'EncryptedPackage'.encode('utf-16-le') + b'\0' * 100
    resp = post(client, 'extract', data, 'a.docx')
    assert resp.status_code == 400 and 'mật khẩu' in resp.get_json()['error']


def test_tc34_truong_translations_lon(client):
    big = 'Dịch dài ' * 80000
    payload = json.dumps([{'id': 0, 'text': big}], ensure_ascii=False)
    assert len(payload.encode('utf-8')) > 600_000
    resp = post(client, 'apply', translations=payload)
    assert resp.status_code == 200
    assert body_texts(resp.data)[0] == big.strip()


def _fake_legacy(monkeypatch, back_fails=False):
    seen = {}

    def to_modern(data, ext):
        seen['modern'] = ext
        return sample(), '.docx'

    def to_legacy(data, ext):
        seen['legacy'] = ext
        if back_fails:
            raise RuntimeError('no converter')
        return OLE + b'converted'

    monkeypatch.setattr(ta, 'convert_legacy_to_modern_bytes', to_modern)
    monkeypatch.setattr(ta, 'convert_modern_to_legacy_bytes', to_legacy)
    return seen


@pytest.mark.parametrize('url', ['auto', 'apply'])
def test_tc35_doc_di_va_ve(client, monkeypatch, url):
    seen = _fake_legacy(monkeypatch)
    resp = post(client, url, OLE + b'old', 'Báo cáo.doc', translations='[{"id":0,"text":"x"}]')
    assert resp.status_code == 200 and resp.mimetype == 'application/msword'
    assert resp.data == OLE + b'converted' and seen == {'modern': '.doc', 'legacy': '.doc'}
    assert f"filename*=UTF-8''{quote('Báo cáo_translated.doc')}" in resp.headers['Content-Disposition']


def test_tc35_chuyen_nguoc_loi_tra_docx(client, monkeypatch):
    _fake_legacy(monkeypatch, back_fails=True)
    resp = post(client, 'auto', OLE + b'old', 'Đề án.doc')
    assert resp.status_code == 200 and resp.mimetype == DOCX_MIME
    assert quote('Đề án_translated.docx') in resp.headers['Content-Disposition']
    assert body_texts(resp.data)[0] == 'VI:Financial Summary'


def test_tc35_rtf_duoi_doc_loi_chuyen_la_400(client, monkeypatch):
    def boom(*a):
        raise RuntimeError('cannot')

    monkeypatch.setattr(ta, 'convert_legacy_to_modern_bytes', boom)
    assert post(client, 'extract', b'{\\rtf1 hi}', 'a.doc').status_code == 400


@pytest.mark.parametrize('url', ['auto', 'apply'])
def test_tc14_api_docm(client, url):
    vba = b'\x00VBA' * 500
    data = make_docx(p(r('Macro body')), macro=True, extra={'word/vbaProject.bin': vba})
    resp = post(client, url, data, 'thu muc/macro.docm', translations='[{"id":0,"text":"Thân"}]')
    assert resp.status_code == 200 and resp.mimetype == DOCM_MIME
    assert 'filename=macro_translated.docm' in resp.headers['Content-Disposition']
    assert entries(resp.data)['word/vbaProject.bin'] == vba


def test_loi_bat_ngo_tra_500_tieng_viet(client, monkeypatch):
    monkeypatch.setattr(ta, 'DocxPackage', lambda data: 1 / 0)
    resp = post(client, 'extract')
    assert resp.status_code == 500 and resp.get_json()['error'].startswith('Lỗi')


def test_qua_gioi_han_tai_len_van_la_413(client, monkeypatch):
    monkeypatch.setitem(app.config, 'MAX_CONTENT_LENGTH', 100)
    assert post(client, 'apply', translations='[]').status_code == 413


# ── Trang ────────────────────────────────────────────────────────────────────

HTML = (ROOT / 'templates/components/workspaces/translate.html').read_text(encoding='utf-8')
CODES = ['vi', 'en', 'zh-CN', 'zh-TW', 'ja', 'ko', 'fr', 'de', 'ru', 'es', 'th', 'lo', 'km']


def _options(select_id):
    block = re.search(r'<select id="%s".*?</select>' % select_id, HTML, re.S).group(0)
    return block, re.findall(r'<option value="([^"]+)"', block)


def test_tc39_ngon_ngu():
    src_block, src = _options('trans-src-lang')
    tgt_block, tgt = _options('trans-tgt-lang')
    assert src == ['auto'] + CODES and tgt == CODES
    assert set(engine.LANGUAGE_CODES) == set(CODES) | {'auto'}
    assert re.search(r'value="auto" selected', src_block) and re.search(r'value="vi" selected', tgt_block)


OLD_IDS = '''workspace-translate app-container trans-src-lang trans-tgt-lang trans-file-input trans-dropzone
trans-selected-file trans-filename trans-filesize btn-trans-mode-auto btn-trans-mode-manual trans-pane-auto
btn-trans-run-auto trans-spinner-auto trans-btn-text-auto trans-status-auto trans-progress-container
trans-progress-text trans-progress-percent trans-progress-bar trans-success-auto trans-success-auto-detail
trans-pane-manual trans-dedup-pre trans-allow-numeric-pre btn-trans-extract trans-table-container
trans-text-count trans-total-raw-count trans-dedup-toggle trans-allow-numeric trans-numeric-badge
trans-import-csv btn-trans-apply trans-numeric-banner trans-banner-num-count trans-tbody trans-error'''.split()

OLD_HANDLERS = [
    'swapTranslateLanguages()', "document.getElementById('trans-file-input').click()",
    'clearSelectedWordFile()', "switchTranslateTab('auto')", "switchTranslateTab('manual')",
    'runAutoWordTranslation()', 'syncDedupToggle(this)', 'syncNumericToggle(this)',
    'extractSegmentsFromWord()', 'autoFillSuggestions()', 'exportBilingualCSV()',
    'importBilingualCSV(event)', 'applyManualTranslations()', 'enableNumericRows()',
    'cancelWordTranslation()']


def test_tc39_id_va_handler_con_du():
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
    new = ['trans-warning', 'trans-tag-note', 'btn-trans-cancel', 'btn-trans-suggest']
    assert set(OLD_IDS + new) <= set(ids)
    handlers = re.findall(r'\bon(?:click|change)="([^"]+)"', HTML)
    assert set(OLD_HANDLERS) <= set(handlers)


def test_tc39_khoi_tien_trinh_va_cau_chu():
    def outer_div(start):
        depth = 0
        for m in re.finditer(r'<div\b|</div>', HTML[start:]):
            depth += 1 if m.group(0) != '</div>' else -1
            if depth == 0:
                return start, start + m.end()
        raise AssertionError('thẻ div không đóng')

    pane = outer_div(HTML.index('<div id="trans-pane-auto"'))
    box = HTML.index('id="trans-progress-container"')
    assert not pane[0] < box < pane[1]
    assert box < pane[0]
    visible = re.sub(r'<!--.*?-->|style="[^"]*"', '', HTML, flags=re.S)
    assert '100%' not in visible
    assert 'không bị giới hạn' not in visible


def test_tc40_ten_tep_khong_vao_innerhtml():
    js = (ROOT / 'static/js/word_translate.js').read_text(encoding='utf-8')
    assert 'PltProgress.parseFilename' in js
    for statement in re.findall(r'innerHTML\s*\+?=\s*(`[^`]*`|[^;\n]*)', js):
        assert not re.search(r'downloadName|file\.name|\bname\b|filename', statement), statement
    assert 'progressDiv' not in js


def test_v2_tieu_de_khoi_thanh_cong():
    assert 'Đã tạo file Word đã dịch' in HTML
    assert 'Dịch thành công tài liệu Word' not in HTML


def test_tc2_khong_emoji_gradient_mau_cung():
    js = (ROOT / 'static/js/word_translate.js').read_text(encoding='utf-8')
    emoji = re.compile('[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FF\uFE0F]')
    for source in (HTML, js):
        assert not emoji.findall(source)
        assert 'gradient' not in source
        assert not re.search(r'(?<!&)#[0-9a-fA-F]{6}\b|(?<!&)#[0-9a-fA-F]{3}\b|rgba?\(', source)
    assert {v.rstrip(';') for v in re.findall(r'\sstyle="([^"]*)"', HTML + js)} <= {'display:none'}


def test_tc3_nhan_va_luu_y():
    for ident in ('trans-src-lang', 'trans-tgt-lang'):
        assert re.search(r'<label class="field-label" for="%s">' % ident, HTML), ident
    more = re.search(r'<details class="more">.*?</details>', HTML, re.S).group(0)
    assert more.count('<li>') == 5
    for text in ('Google', 'MyMemory', 'Internet', 'SmartArt', 'ngắt dòng', '&lt;1&gt;'):
        assert text in more, text
    for tag in re.findall(r'<button\b[^>]*class="icon-btn"[^>]*>', HTML):
        assert 'aria-label="' in tag, tag


def test_tc5_dropzone_va_tab_con():
    zone = re.search(r'<div id="trans-dropzone"[^>]*>', HTML).group(0)
    assert 'role="button"' in zone and 'tabindex="0"' in zone
    assert not re.search(r'ondrag|onkeydown|ondrop', zone)
    tablist = re.search(r'<div class="tool-subtabs"[^>]*>', HTML).group(0)
    assert 'role="tablist"' in tablist and 'onkeydown="wtTabKeydown(event)"' in tablist
    assert 'data-subtab' not in HTML
    for mode, selected, index in (('auto', 'true', '0'), ('manual', 'false', '-1')):
        tab = re.search(r'<button[^>]*id="btn-trans-mode-%s"[^>]*>' % mode, HTML).group(0)
        for part in ('role="tab"', 'aria-controls="trans-pane-%s"' % mode,
                     'aria-selected="%s"' % selected, 'tabindex="%s"' % index):
            assert part in tab, (mode, part)


def test_vung_canh_bao_luon_hien_va_nhap_csv_bam_duoc():
    live = re.search(r'<div id="trans-warning-live"[^>]*>', HTML).group(0)
    assert 'role="status"' in live and 'display:none' not in live
    button = re.search(r'<button[^>]*trans-import-csv[^>]*>', HTML)
    assert button and '.click()' in button.group(0)

