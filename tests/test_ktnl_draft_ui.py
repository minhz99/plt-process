"""Nghiệm thu KTNL 1.6.0, giao diện bản nháp (TC26): HTML và JS chạy bằng node, DOM giả."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "static" / "js" / "ktnl_handler.js"
HTML = ROOT / "templates" / "components" / "workspaces" / "ktnl.html"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")
EVIL = '<img src=x onerror=alert(1)>'

RUNNER = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const html = [];                       // mọi chuỗi được đưa vào DOM dưới dạng HTML
function el(tag) {
  const o = { tag, children: [], style: {}, listeners: {}, value: '', textContent: '',
    checked: false, disabled: false,
    append(...c) { o.children.push(...c); }, appendChild(c) { o.children.push(c); },
    replaceChildren(...c) { o.children = c; },
    insertAdjacentHTML(_p, s) { html.push(String(s)); },
    addEventListener(n, f) { o.listeners[n] = f; },
    select() {}, remove() {}, click() {} };
  let inner = '';
  Object.defineProperty(o, 'innerHTML', { get: () => inner, set: v => { inner = String(v); html.push(inner); } });
  return o;
}
const els = {};
const document = {
  getElementById: id => els[id] || (els[id] = el('#' + id)),
  createElement: el, body: el('body'), addEventListener() {}, querySelectorAll: () => [],
  execCommand: () => false,
};
const store = {};
const localStorage = input.storageThrows
  ? { getItem() { throw new Error('chan'); }, setItem() { throw new Error('chan'); } }
  : { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
const requests = [];
const replies = input.replies || {};
async function fetch(url, opt) {
  requests.push({ url, body: opt && opt.body });
  const list = replies[url] || [{}];
  const data = list.length > 1 ? list.shift() : list[0];
  const status = data.__status || 200;
  return { ok: status < 400, status, json: async () => data, blob: async () => ({}),
    headers: { get: () => null } };
}
class FormData { constructor() { this.parts = []; } append(k, v) { this.parts.push([k, v]); } }
const window = { isSecureContext: false };
const ctx = { document, localStorage, fetch, FormData, window, navigator: {}, console,
  setTimeout: () => 0, clearTimeout() {}, URL: { createObjectURL: () => 'blob:', revokeObjectURL() {} },
  input, els, html, requests, store };
ctx.find = function find(node, pred, out = []) {
  if (pred(node)) out.push(node);
  (node.children || []).forEach(c => find(c, pred, out));
  return out;
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(input.js, 'utf8'), ctx);
vm.runInContext('(async () => {' + input.script + '})()', ctx)
  .then(out => process.stdout.write(JSON.stringify(out === undefined ? null : out)))
  .catch(e => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def run(script, **extra):
    r = subprocess.run([NODE, "-e", RUNNER],
                       input=json.dumps({"js": str(JS), "script": script, **extra}),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def section(sid="a", sig="s1", text="Bản gốc", **kw):
    return {"id": sid, "group": "Nhóm", "title": "Mục " + sid, "text": text,
            "facts": ["x = 1"], "source": "auto", "sig": sig, **kw}


# ══════════════════════ HTML ══════════════════════

@pytest.mark.parametrize("prefix", ["ktnl_draft_", "ktnl_gp_draft_"])
@pytest.mark.parametrize("part", ["card", "msg", "count", "body"])
def test_tc26_html_ids(prefix, part):
    assert HTML.read_text(encoding="utf-8").count(f'id="{prefix}{part}"') == 1


def test_tc26_buttons_and_innerhtml_budget():
    html = HTML.read_text(encoding="utf-8")
    assert "ktnlDraftLoad('dlnl')" in html and "ktnlDraftLoad('gp')" in html
    assert len(re.findall(r"\.innerHTML\s*=", JS.read_text(encoding="utf-8"))) <= 10


# ══════════════════════ merge và edits ══════════════════════

@needs_node
def test_tc26_merge():
    saved = {
        "a": {"text": "sửa a", "approved": True, "sig": "s1"},
        "b": {"text": "sửa b", "approved": True, "sig": "cu"},
        "c": {"text": None, "approved": True, "sig": "cu"},
        "vang": {"text": "giữ lại", "approved": False, "sig": "z"},
    }
    sections = [section("a"), section("b"), section("c"), section("d")]
    out = run("return ktnlDraftMerge(input.sections, input.saved);",
              sections=sections, saved=saved)
    assert out["a"] == {"text": "sửa a", "approved": True, "sig": "s1", "candidate": None}
    assert out["b"]["text"] is None and out["b"]["approved"] is False
    assert out["b"]["sig"] == "s1" and out["b"]["candidate"]["text"] == "sửa b"
    assert "Bản gốc đã thay đổi" in out["b"]["candidate"]["label"]
    for k in ("c", "d"):
        assert out[k] == {"text": None, "approved": False, "sig": "s1", "candidate": None}
    assert out["vang"] == saved["vang"]


@needs_node
def test_tc26_edits_only_changed_or_approved():
    items = {"a": {"text": "mới", "approved": False, "sig": "1"},
             "b": {"text": None, "approved": True, "sig": "2"},
             "c": {"text": None, "approved": False, "sig": "3"},
             "d": {"text": "", "approved": False, "sig": "4"},
             "vang": {"text": "x", "approved": True, "sig": "5"}}
    out = run("ktnlDraft.gp = {sections: input.sections, items: input.items};"
              "return ktnlDraftEdits('gp');",
              sections=[section(k) for k in "abcd"], items=items)
    assert out == {"a": {"approved": False, "sig": "1", "text": "mới"},
                   "b": {"approved": True, "sig": "2"},
                   "d": {"approved": False, "sig": "4", "text": ""}}


# ══════════════════════ tải, hiển thị, lưu ══════════════════════

LOAD = """
ktnlFiles.dlnl = {name: 'a.xlsx', size: 1, lastModified: 2};
els.ktnl_chapter_material = {value: '3'};
const okLoad = await ktnlDraftLoad('dlnl');
const body = els.ktnl_draft_body;
"""


def replies(*sections, warnings=()):
    return {"/api/ktnl/draft": [{"kind": "dlnl", "company": "Giả", "warnings": list(warnings),
                                 "sections": list(sections)}],
            "/api/ktnl/check-numbers": [{"numbers": []}]}


@needs_node
def test_tc26_content_is_not_parsed_as_html():
    evil = section(EVIL, text=EVIL, group=EVIL, title=EVIL, facts=[EVIL], source=EVIL)
    out = run(LOAD + "return {okLoad, html, areas: find(body, n => n.tag === 'textarea')"
              ".map(n => n.value), texts: find(body, n => n.textContent).map(n => n.textContent)};",
              replies=replies(evil, warnings=[EVIL]))
    assert out["okLoad"] is True
    assert not any("<img" in s for s in out["html"])
    assert any("&lt;img" in s for s in out["html"])
    assert EVIL in out["areas"] and EVIL in out["texts"]


@needs_node
def test_tc26_typing_saves_and_reload_restores():
    out = run(LOAD + """
const box = () => find(els.ktnl_draft_body, n => n.tag === 'textarea')[0];
const first = box();
first.value = 'Câu gõ tay';
first.listeners.input();
const edits = ktnlDraftEdits('dlnl');
const saved = JSON.parse(store['ktnl_draft:dlnl:a.xlsx:1:2']);
ktnlDraftDrop('dlnl');
const dropped = ktnlDraft.dlnl;
await ktnlDraftLoad('dlnl');
return {edits, saved, dropped, again: box().value, raw: store['ktnl_draft:dlnl:a.xlsx:1:2']};
""", replies=replies(section()))
    assert out["edits"] == {"a": {"approved": False, "sig": "s1", "text": "Câu gõ tay"}}
    assert out["saved"]["a"]["text"] == "Câu gõ tay" and out["dropped"] is None
    assert out["again"] == "Câu gõ tay"
    assert "x = 1" not in out["raw"] and "Bản gốc" not in out["raw"]


@needs_node
def test_tc26_broken_local_storage():
    out = run(LOAD + """
const box = find(body, n => n.tag === 'textarea')[0];
box.value = 'Vẫn gõ được';
box.listeners.input();
ktnlDraftDrop('dlnl');
const again = await ktnlDraftLoad('dlnl');
return {okLoad, again};
""", replies=replies(section()), storageThrows=True)
    assert out == {"okLoad": True, "again": True}


GENERATE = """
for (const id of ['ktnl_chapter_material', 'ktnl_chapter_energy', 'ktnl_chapter_gp',
                  'ktnl_photo_slots']) els[id] = {value: ''};
document.getElementById('ktnl_include_summary');
document.getElementById('ktnl_update_fields');
"""


def sent_edits():
    return ("const gen = requests.filter(r => r.url === '/api/ktnl/generate-dlnl');"
            "return {n: gen.length, edits: gen.map(r => (r.body.parts.find(p => p[0] === 'edits')"
            " || [null, null])[1]), msg: (els.ktnl_progress || {}).textContent};")


@needs_node
def test_tc26_generate_sends_edits_only_when_present():
    out = run(GENERATE + LOAD + "await ktnlGenerate('dlnl');"
              "ktnlDraft.dlnl.items.a.approved = true; await ktnlGenerate('dlnl');"
              + sent_edits(), replies=replies(section()))
    assert out["n"] == 2 and out["edits"][0] is None
    assert json.loads(out["edits"][1]) == {"a": {"approved": True, "sig": "s1"}}


@needs_node
def test_tc26_stale_draft_with_changed_source_blocks_generate():
    r = replies(section())
    r["/api/ktnl/draft"].append({"warnings": [], "sections": [section(sig="s2", text="Gốc mới")]})
    out = run(GENERATE + LOAD + """
ktnlDraft.dlnl.items.a.text = 'sửa trên bản cũ';
ktnlDraftStale('dlnl');
await ktnlGenerate('dlnl');
""" + sent_edits(), replies=r)
    assert out["n"] == 0
    assert "bản gốc đã thay đổi" in out["msg"]


# ══════════════════════ TC55 (vòng 3): bản lưu chỉ có giải pháp thư viện ══════════════════════

LIB_KEY = "ktnl_draft:gp:library"
LIB_LABEL = "Bản bạn sửa ở báo cáo trước"

GP_LIB = GENERATE + """
localStorage.removeItem = k => { delete store[k]; };
vm_sel = () => { ktnlSel = [{src: 'library', id: 'x', name: 'Giả', checked: true}]; };
vm_sel();
const box = () => find(els.ktnl_gp_draft_body, n => n.tag === 'textarea')[0];
const gens = () => requests.filter(r => r.url === '/api/ktnl/generate-gp')
  .map(r => (r.body.parts.find(p => p[0] === 'edits') || [null, null])[1]);
"""


def gp_replies(*sections):
    return {"/api/ktnl/draft": [{"warnings": [], "sections": list(sections)}],
            "/api/ktnl/check-numbers": [{"numbers": []}]}


def saved_script(items):
    return f"store[{json.dumps(LIB_KEY)}] = {json.dumps(json.dumps(items))};"


def old(text="Bản sửa cũ", approved=True, sig="s1", candidate=None):
    return {"text": text, "approved": approved, "sig": sig, "candidate": candidate}


@needs_node
@pytest.mark.parametrize("sig", ["s1", "cu"], ids=["cung-ban-goc", "ban-goc-doi"])
def test_tc55_saved_library_draft_is_only_a_suggestion(sig):
    out = run(saved_script({"a": old(sig=sig)}) + GP_LIB + """
await ktnlDraftLoad('gp');
const item = ktnlDraft.gp.items.a;
const shown = box().value;
await ktnlGenerate('gp');
return {item, shown, edits: gens(), saved: JSON.parse(store['ktnl_draft:gp:library']).a};
""", replies=gp_replies(section()))
    want = {"text": None, "approved": False, "sig": "s1",
            "candidate": {"label": LIB_LABEL, "text": "Bản sửa cũ"}}
    assert out["item"] == want and out["saved"] == want
    assert out["shown"] == "Bản gốc"
    assert out["edits"] == [None]                 # không chặn xuất, không gửi bản cũ


@needs_node
def test_tc55_suggestion_survives_reload_and_can_be_used():
    out = run(saved_script({"a": old()}) + GP_LIB + """
await ktnlDraftLoad('gp');
ktnlDraftDrop('gp');                       // như mở lại trang
await ktnlDraftLoad('gp');
const again = ktnlDraft.gp.items.a.candidate;
const use = find(els.ktnl_gp_draft_body, n => n.tag === 'button' && n.textContent === 'Dùng bản này')[0];
use.listeners.click();
await ktnlGenerate('gp');
return {again, edits: gens()};
""", replies=gp_replies(section()))
    assert out["again"] == {"label": LIB_LABEL, "text": "Bản sửa cũ"}
    assert json.loads(out["edits"][0]) == {"a": {"approved": False, "sig": "s1",
                                                 "text": "Bản sửa cũ"}}


@needs_node
def test_tc55_approved_without_text_is_dropped_and_missing_sections_held():
    out = run(saved_script({"a": old(text=None), "vang": old("Mục chưa hiện")}) + GP_LIB + """
await ktnlDraftLoad('gp');
return ktnlDraft.gp.items;
""", replies=gp_replies(section()))
    assert out["a"] == {"text": None, "approved": False, "sig": "s1", "candidate": None}
    assert out["vang"]["text"] is None and out["vang"]["approved"] is False
    assert out["vang"]["candidate"] == {"label": LIB_LABEL, "text": "Mục chưa hiện"}


@needs_node
def test_tc55_same_session_keeps_edits_then_reset_forgets():
    out = run(GP_LIB + """
await ktnlDraftLoad('gp');
box().value = 'Sửa trong phiên'; box().listeners.input();
ktnlDraftStale('gp');
await ktnlGenerate('gp');
const kept = ktnlDraft.gp.items.a;
els.ktnl_gp_input = {value: ''};
ktnlReset('gp');
const after = {draft: ktnlDraft.gp, saved: store['ktnl_draft:gp:library'] || null};
vm_sel();
await ktnlDraftLoad('gp');
return {kept, edits: gens(), after, fresh: ktnlDraft.gp.items.a};
""", replies=gp_replies(section()))
    assert out["kept"]["text"] == "Sửa trong phiên" and out["kept"]["candidate"] is None
    assert json.loads(out["edits"][0])["a"]["text"] == "Sửa trong phiên"
    assert out["after"] == {"draft": None, "saved": None}
    assert out["fresh"] == {"text": None, "approved": False, "sig": "s1", "candidate": None}


@needs_node
def test_tc55_with_gp_file_saved_edit_still_applies():
    out = run("""
ktnlFiles.gp = {name: 'g.xlsx', size: 1, lastModified: 2};
store['ktnl_draft:gp:g.xlsx:1:2'] = JSON.stringify({a: {text: 'Bản của file', approved: true, sig: 's1'}});
""" + GP_LIB + "await ktnlDraftLoad('gp'); return ktnlDraft.gp.items.a;",
              replies=gp_replies(section()))
    assert out == {"text": "Bản của file", "approved": True, "sig": "s1", "candidate": None}


# ══════════════════════ TC56 (vòng 3): nhắc bản sửa chưa dùng, mục quá dài ══════════════════════

UNUSED = "Bản sửa đã lưu chưa được dùng"
KEY = "ktnl_draft:dlnl:a.xlsx:1:2"


@needs_node
@pytest.mark.parametrize("items,note", [
    ({"a": old(approved=False)}, True),
    ({"a": old(text=None, approved=True)}, True),
    ({"a": old(text="", approved=False)}, True),
    ({"a": old(None, False, candidate={"label": "Bản gốc đã thay đổi - bản bạn sửa trước đó",
                                       "text": "cũ"})}, True),
    ({"a": old(None, False, candidate={"label": "Bản AI đề xuất", "text": "ai"})}, False),
    ({"a": old(text=None, approved=False)}, False),
    ({}, False),
], ids=["sua", "duyet", "xoa-muc", "ban-goc-doi", "chi-ai", "khong-sua", "rong"])
def test_tc56_unused_note_when_draft_not_opened(items, note):
    out = run(f"store[{json.dumps(KEY)}] = {json.dumps(json.dumps(items))};" + GENERATE + """
ktnlFiles.dlnl = {name: 'a.xlsx', size: 1, lastModified: 2};
await ktnlGenerate('dlnl');
""" + sent_edits())
    assert out["n"] == 1 and out["edits"] == [None]          # vẫn xuất
    assert out["msg"].startswith("Đã tạo xong") and (UNUSED in out["msg"]) is note


@needs_node
def test_tc56_no_note_once_draft_is_open():
    out = run(GENERATE + LOAD + """
ktnlDraft.dlnl.items.a.approved = true; ktnlDraftSave('dlnl');
await ktnlGenerate('dlnl');
""" + sent_edits(), replies=replies(section()))
    assert out["n"] == 1 and UNUSED not in out["msg"]


@needs_node
@pytest.mark.parametrize("length,too_long", [(19999, False), (20000, False), (20001, True)])
def test_tc56_textarea_limit(length, too_long):
    out = run(LOAD + """
const box = find(els.ktnl_draft_body, n => n.tag === 'textarea')[0];
return {max: box.maxLength || null, readOnly: box.readOnly,
  buttons: find(els.ktnl_draft_body, n => n.tag === 'button').map(n => n.textContent),
  texts: find(els.ktnl_draft_body, n => n.textContent).map(n => n.textContent)};
""", replies=replies(section(text="a" * length)))
    assert out["readOnly"] is too_long
    assert out["max"] == (None if too_long else 20000)
    assert ("Khôi phục bản gốc" in out["buttons"]) is not too_long
    assert any("Mục quá dài" in t for t in out["texts"]) is too_long


@needs_node
def test_tc56_too_long_section_never_sends_text_and_long_candidate_refused():
    out = run(f"store[{json.dumps(KEY)}] = JSON.stringify("
              "{a: {text: 'sửa', approved: false, sig: 's1'}});" + GENERATE + LOAD +
              "await ktnlGenerate('dlnl');" + sent_edits(),
              replies=replies(section(text="a" * 20001)))
    assert out["n"] == 1 and out["edits"] == [None]
    out = run(LOAD + """
ktnlDraft.dlnl.items.a.candidate = {label: 'Bản AI đề xuất', text: 'b'.repeat(20001)};
ktnlDraftRender('dlnl');
find(els.ktnl_draft_body, n => n.tag === 'button' && n.textContent === 'Dùng bản này')[0]
  .listeners.click();
return ktnlDraft.dlnl.items.a.text;
""", replies=replies(section()))
    assert out is None
