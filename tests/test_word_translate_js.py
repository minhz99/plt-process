"""static/js/word_translate.js chạy trong vm của node với DOM và fetch giả: TC36-TC38."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='không có node')

_HARNESS = r"""
const vm = require('vm');
const fs = require('fs');
const root = process.argv[1];

const unescapeHtml = s => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
    .replace(/&#039;/g, "'").replace(/&amp;/g, '&');
function element() {
    let html = '';
    const el = {
        style: {}, value: '', innerText: '', textContent: '', disabled: false, checked: false,
        children: [], attrs: {}, classList: { add() {}, remove() {} },
        appendChild(c) { this.children.push(c); }, remove() {}, click() {}, addEventListener() {},
        getAttribute(n) { return n in this.attrs ? this.attrs[n] : null; },
        setAttribute(n, v) { this.attrs[n] = v; },
    };
    Object.defineProperty(el, 'innerHTML', {
        get: () => html,
        set(v) {
            html = v;
            el.children = [];
            el.textarea = null;
            const m = /<textarea([^>]*)>([\s\S]*?)<\/textarea>/.exec(v);
            if (m) {
                const t = element();
                for (const a of m[1].matchAll(/([\w-]+)="([^"]*)"/g)) t.attrs[a[1]] = unescapeHtml(a[2]);
                t.value = unescapeHtml(m[2]);
                el.textarea = t;
            }
        },
    });
    return el;
}
const elements = {};
const byId = id => (elements[id] = elements[id] || element());
const downloads = [];
const document = {
    addEventListener() {},
    getElementById: byId,
    createElement: () => { const e = element(); e.click = () => downloads.push(e.download); return e; },
    body: element(),
    querySelectorAll: sel => sel === '.trans-input-row'
        ? byId('trans-tbody').children.map(tr => tr.textarea).filter(Boolean) : [],
};
const context = {
    document, console, setTimeout, clearTimeout, AbortController, Blob,
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
    FormData: class { constructor() { this.fields = {}; } append(k, v) { this.fields[k] = v; } },
};
context.window = context;
vm.createContext(context);
for (const f of ['static/js/tool_progress.js', 'static/js/word_translate.js']) {
    vm.runInContext(fs.readFileSync(root + '/' + f, 'utf8'), context, { filename: f });
}
const run = code => vm.runInContext(code, context);
const out = value => process.stdout.write(JSON.stringify(value));
"""


def node(script):
    proc = subprocess.run([NODE, '-e', _HARNESS + script, str(ROOT)], capture_output=True,
                          text=True, encoding='utf-8', timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def parse_csv(text):
    return node('out(context.wtParseCsv(%s));' % json.dumps(text))


@pytest.mark.parametrize('text,rows', [
    ('\ufeffa,b\r\n1,2\r\n', [['a', 'b'], ['1', '2']]),
    ('a;b;c\n1;x, y;3', [['a', 'b', 'c'], ['1', 'x, y', '3']]),
    ('a,b\r1,2', [['a', 'b'], ['1', '2']]),
    ('a\tb\n1\t2', [['a', 'b'], ['1', '2']]),
    ('sep=;\r\na,b;c', [['a,b', 'c']]),
    ('"say ""hi""",b', [['say "hi"', 'b']]),
    ('a,,c\n,,\n\n,x,', [['a', '', 'c'], ['', 'x', '']]),
    ('1,"line one\r\nline two",3', [['1', 'line one\r\nline two', '3']]),
    ('"a;b;c",d', [['a;b;c', 'd']]),
    ('', []),
], ids=['bom-crlf', 'cham-phay', 'cr', 'tab', 'sep', 'ngoac-kep', 'o-rong', 'xuong-dong',
        'dau-trong-ngoac', 'rong'])
def test_tc36_parse_csv(text, rows):
    assert parse_csv(text) == rows


def test_tc36_khu_hoi():
    rows = [['STT', 'Van_Ban_Goc', 'Ban_Dich'], ['1', 'a "b", c;d', 'x\ny\r\nz'], ['2', '<1>t</1>\t', '']]
    assert node('const rows = %s; out(context.wtParseCsv(rows.map(context.wtCsvRow).join("\\r\\n")));'
                % json.dumps(rows)) == rows


def test_tc37_pending_texts():
    segments = [
        {'text': 'a', 'translated': ''}, {'text': 'a', 'translated': ''},
        {'text': 'b', 'translated': 'đã có'}, {'text': 'c', 'translated': '', 'translatable': False},
        {'text': 'd', 'translated': '   ', 'translatable': True}, {'text': 'e'},
    ]
    assert node('out(context.wtPendingTexts(%s));' % json.dumps(segments)) == ['a', 'd', 'e']


def flow(mode, entry='runAutoWordTranslation'):
    return node(r"""
const MODE = %s;
const segments = [];
for (let i = 0; i < (MODE === 'empty' ? 0 : 130); i++) segments.push({ id: i, text: 'cau "' + i + '" <x>', count: 1, translatable: true, translated: '' });
byId('trans-src-lang').value = 'en';
byId('trans-tgt-lang').value = 'vi';
const calls = { extract: 0, suggest: 0, apply: 0 };
let payload = null;
let batchSizes = [];
const reply = (status, data) => ({ ok: status < 400, status, json: async () => data,
    blob: async () => new Blob(['x']), headers: { get: () => null } });
context.fetch = async (url, options) => {
    if (url.endsWith('/extract')) {
        calls.extract++;
        if (MODE === 'extract400') return reply(400, { error: 'tep hong' });
        if (MODE === 'offline') throw new TypeError('failed to fetch');
        return reply(200, { segments });
    }
    if (url.endsWith('/apply')) {
        calls.apply++;
        if (MODE === 'apply500') return reply(500, { error: 'loi tao file' });
        payload = JSON.parse(options.body.fields.translations);
        return reply(200, {});
    }
    calls.suggest++;
    const texts = JSON.parse(options.body).texts;
    batchSizes.push(texts.length);
    if (MODE === 'typing' && calls.suggest === 1) {
        const box = document.querySelectorAll('.trans-input-row')[5];
        box.value = 'tay toi go';
        context.handleTranslationInput(box);
    }
    if (MODE === 'net2' && calls.suggest === 2) return reply(502, { error: 'mat mang', network: true });
    if (MODE === 'net1') return reply(502, { error: 'mat mang', network: true });
    if (MODE === 'bad2' && calls.suggest === 2) return reply(502, { error: 'rong', network: false });
    if (MODE === 'cancel' && calls.suggest === 2) {
        context.cancelWordTranslation();
        const err = new Error('aborted'); err.name = 'AbortError'; throw err;
    }
    if (MODE === 'none') return reply(200, { translations: texts.map(() => ''), failed: texts.map((t, i) => i) });
    if (MODE === 'echo_bad2' && calls.suggest === 2) return reply(502, { error: 'rong', network: false });
    if (MODE.startsWith('echo')) return reply(200, { translations: texts, failed: [] });
    return reply(200, { translations: texts.map(t => 'VI ' + t), failed: [] });
};
(async () => {
    run("selectedWordFile = { name: 'bao cao.docx', size: 10 }");
    const entry = '%s';
    if (entry === 'autoFillSuggestions') await context.extractSegmentsFromWord();
    await context[entry]();
    const boxes = document.querySelectorAll('.trans-input-row');
    out({ calls, batchSizes, payload, downloads, status: byId('trans-status-auto').innerText,
        translated: run('extractedSegments.map(s => s.translated)'),
        box5: boxes[5] && boxes[5].value,
        error: byId('trans-error').style.display === 'block' ? byId('trans-error').innerHTML : '',
        warning: byId('trans-warning').style.display === 'block' ? byId('trans-warning').textContent : '',
        running: run('wtJob !== null') });
})();
""" % (json.dumps(mode), entry))


def test_tc38_130_cau_ba_lo_va_khong_ghi_de():
    res = flow('typing')
    assert res['batchSizes'] == [60, 60, 10]
    assert res['calls'] == {'extract': 1, 'suggest': 3, 'apply': 1}
    assert res['box5'] == 'tay toi go' and res['translated'][5] == 'tay toi go'
    assert res['payload'][5]['text'] == 'tay toi go'
    assert res['payload'][129]['text'] == 'VI cau "129" <x>'
    assert res['downloads'] == ['bao cao_translated.docx']
    assert not res['error'] and not res['warning'] and res['running'] is False


def test_tc38_mat_mang_o_lo_2():
    res = flow('net2')
    assert res['calls']['suggest'] == 2 and res['calls']['apply'] == 1
    assert all(res['translated'][:60]) and not any(res['translated'][60:])
    assert '70' in res['warning']


def test_tc38_lo_khong_phai_loi_mang_thi_di_tiep():
    res = flow('bad2')
    assert res['calls']['suggest'] == 3 and res['calls']['apply'] == 1
    assert not any(res['translated'][60:120]) and all(res['translated'][120:])


def test_tc38_huy_giua_chung():
    res = flow('cancel')
    assert res['calls']['suggest'] == 2 and res['calls']['apply'] == 0
    assert all(res['translated'][:60]) and not any(res['translated'][60:])
    assert 'Đã huỷ' in res['warning'] and not res['error'] and res['running'] is False


def test_tc38_lo_dau_mat_mang_khong_tao_file():
    res = flow('net1')
    assert res['calls'] == {'extract': 1, 'suggest': 1, 'apply': 0}
    assert 'mat mang' in res['error'] and res['downloads'] == []


# ── Vòng 2: trạng thái khi lỗi (V4) và cảnh báo dịch giống bản gốc (V5) ──────

@pytest.mark.parametrize('mode,message', [
    ('extract400', 'tep hong'), ('offline', 'START.cmd'), ('apply500', 'loi tao file'),
    ('empty', 'không chứa văn bản'), ('none', 'Không dịch được'), ('net1', 'mat mang'),
])
def test_v4_loi_thi_trang_thai_chua_dich_duoc(mode, message):
    res = flow(mode)
    assert res['status'] == 'Chưa dịch được'
    assert message in res['error']
    assert res['downloads'] == [] and res['running'] is False


def test_v4_huy_khong_phai_loi():
    res = flow('cancel')
    assert res['status'].startswith('Đã huỷ') and not res['error']


def mostly(segments):
    return node('out(context.wtMostlyUnchanged(%s));' % json.dumps(segments))


def segs(same, changed, **extra):
    return [{'text': f's{i}', 'translated': f's{i}' if i < same else f'd{i}', 'machine': True,
             'translatable': True, **extra} for i in range(same + changed)]


@pytest.mark.parametrize('same,changed,expected', [
    (10, 0, True), (8, 2, True), (7, 3, False), (5, 0, True), (4, 1, True), (3, 2, False),
    (4, 0, False), (3, 0, False), (0, 0, False),
])
def test_v5_nguong(same, changed, expected):
    assert mostly(segs(same, changed)) is expected


@pytest.mark.parametrize('segments', [
    segs(10, 0, machine=False),
    segs(10, 0, translatable=False),
    segs(1, 0) * 10,
    segs(4, 0) + [{'text': 'typed', 'translated': 'typed', 'machine': False}],
    segs(4, 0) + [{'text': 'blank', 'translated': '', 'machine': False}],
], ids=['nguoi-go', 'khong-can-dich', 'cau-lap', '4-may-1-go', '4-may-1-trong'])
def test_v5_chi_dem_cau_duy_nhat_dich_may(segments):
    assert mostly(segments) is False


SAME = 'giống hệt bản gốc'


def test_v5_dich_tu_dong_canh_bao_va_van_tao_file():
    res = flow('echo')
    assert SAME in res['warning'] and 'chưa dịch được' not in res['warning']
    assert res['calls']['apply'] == 1 and res['downloads'] and not res['error']


def test_v5_dich_tu_dong_hai_canh_bao():
    res = flow('echo_bad2')
    assert SAME in res['warning'] and '60 câu chưa dịch được' in res['warning']
    assert res['calls']['apply'] == 1


@pytest.mark.parametrize('mode,failed', [('echo', False), ('echo_bad2', True)])
def test_v5_nut_goi_y(mode, failed):
    res = flow(mode, 'autoFillSuggestions')
    assert SAME in res['warning']
    assert ('chưa dịch được' in res['warning']) is failed
    assert res['calls']['apply'] == 0


def test_v5_dich_binh_thuong_khong_canh_bao():
    assert flow('ok')['warning'] == ''


@pytest.mark.parametrize('toggle', ['syncDedupToggle', 'syncNumericToggle'])
def test_tc8_tich_o_khi_chua_trich_xuat(toggle):
    got = node("""
context.%s({ checked: false });
out([byId('trans-tbody').innerHTML, byId('trans-table-container').style.display || null]);""" % toggle)
    assert got == ['', None]


def test_tc8_moi_luc_mot_nut_chinh():
    shown, reset = node("""
const view = () => [byId('trans-table-container').style.display, byId('trans-pre-options').style.display,
  byId('btn-trans-extract').className];
context.renderBilingualTable([{ id: 0, text: 'a', translatable: true, translated: '' }]);
const shown = view();
context.wtReset();
out([shown, view()]);""")
    assert shown == ['flex', 'none', 'btn-ghost']
    assert reset == ['none', '', 'btn-primary']


def test_tc6_thanh_khong_xac_dinh_ca_lan_hai():
    states = node("""
const classes = new Set();
byId('trans-progress-box').classList = { add: c => classes.add(c), remove: c => classes.delete(c) };
const bar = byId('trans-progress-bar');
const progress = context.wtProgress();
const states = [];
const snap = () => states.push([classes.has('is-indeterminate'), bar.style.width || '', bar.style.animation || '']);
progress.indeterminate('a'); snap();
progress.set(100, 'b'); snap();
progress.hide();
progress.indeterminate('c'); snap();
out(states);""")
    assert states[0] == [True, '', ''] and states[2] == [True, '', '']
    assert states[1][0] is False and states[1][1] == '100%'


@pytest.mark.parametrize('start,key,want', [
    ('auto', 'ArrowRight', 'manual'), ('auto', 'ArrowLeft', 'manual'), ('manual', 'ArrowRight', 'auto'),
    ('manual', 'Home', 'auto'), ('auto', 'End', 'manual'), ('auto', 'a', None), ('auto', 'Enter', None),
])
def test_tc5_phim_doi_tab(start, key, want):
    focused, prevented, tabs = node("""
let focused = null, prevented = false;
for (const m of ['auto', 'manual']) byId('btn-trans-mode-' + m).focus = () => { focused = m; };
context.wtTabKeydown({ key: %s, target: { id: 'btn-trans-mode-%s' }, preventDefault: () => { prevented = true; } });
out([focused, prevented, ['auto', 'manual'].map(m => [byId('btn-trans-mode-' + m).attrs['aria-selected'] || null,
  byId('btn-trans-mode-' + m).tabIndex ?? null, byId('trans-pane-' + m).style.display ?? null])]);
""" % (json.dumps(key), start))
    assert (focused, prevented) == (want, want is not None)
    if want:
        on, off = ['true', 0, ''], ['false', -1, 'none']
        assert tabs == ([on, off] if want == 'auto' else [off, on])

