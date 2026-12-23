"""Nghiệm thu KTNL 1.10.0, hộp "Cài đặt AI" (TC11-TC13): HTML và JS chạy bằng node, DOM giả."""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser

import pytest

from tests.test_ktnl_draft_ui import EVIL, HTML, JS, LOAD, needs_node, replies, run, section

SETTINGS = "/api/ktnl/ai/settings"
MODELS = "/api/ktnl/ai/models"
REWRITE = "/api/ktnl/ai/rewrite"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
OPENAI = "https://api.openai.com/v1"
KEY = "khoa-go-vao-123"


def info(url=GEMINI, model="m-cu", source="app", host="generativelanguage.googleapis.com"):
    return {"url": url, "model": model, "has_key": bool(source), "source": source, "host": host}


NONE = info("", "", "", "")


# ══════════════════════ TC11: HTML ══════════════════════

class Page(HTMLParser):
    VOID = {"input", "br", "img", "meta", "link", "hr"}

    def __init__(self):
        super().__init__()
        self.stack, self.nodes = [], []

    def handle_starttag(self, tag, attrs):
        node = (tag, dict(attrs), tuple(self.stack))
        self.nodes.append(node)
        if tag not in self.VOID:
            self.stack.append(node[:2])

    def handle_endtag(self, tag):
        if tag not in self.VOID:
            assert self.stack and self.stack[-1][0] == tag, f"thẻ lệch: {tag}"
            self.stack.pop()


def page():
    p = Page()
    p.feed(HTML.read_text(encoding="utf-8"))
    assert p.stack == []
    return p.nodes


def in_dialog():
    return [n for n in page() if any(tag == "dialog" for tag, _ in n[2])]


def test_tc11_buttons_and_single_dialog_outside_workspaces():
    nodes = page()
    openers = [n for n in nodes if n[1].get("onclick") == "ktnlAiOpen()"]
    assert len(openers) == 2
    spaces = [[a["id"] for _, a in n[2] if a.get("id", "").startswith("workspace-")]
              for n in openers]
    assert spaces == [["workspace-ktnl"], ["workspace-ktnl-gp"]]
    dialog, = [n for n in nodes if n[0] == "dialog"]
    assert dialog[2] == () and dialog[1]["id"] == "ktnl_ai_dialog"
    assert dialog[1]["onclose"] == "ktnlAiClosed()"
    assert dialog[1]["aria-labelledby"] == "ktnl_ai_title"
    ids = [a["id"] for _, a, _ in nodes if "id" in a]
    assert len(ids) == len(set(ids))


def test_tc11_fields_labelled_unnamed_and_one_submit():
    nodes = in_dialog()
    fields = [n for n in nodes if n[0] in ("input", "select", "textarea")]
    labels = {a.get("for") for tag, a, _ in nodes if tag == "label"}
    assert {a["id"] for _, a, _ in fields} == labels == {
        "ktnl_ai_service", "ktnl_ai_url", "ktnl_ai_key", "ktnl_ai_model"}
    assert not any("name" in a for _, a, _ in nodes)
    buttons = [a for tag, a, _ in nodes if tag == "button"]
    assert all("type" in a for a in buttons)
    assert [a["type"] for a in buttons].count("submit") == 1
    key = next(a for _, a, _ in fields if a["id"] == "ktnl_ai_key")
    assert key["type"] == "password" and key["autocomplete"] == "new-password"
    assert "value" not in key
    form = next(a for tag, a, _ in nodes if tag == "form")
    assert form["onsubmit"] == "event.preventDefault(); ktnlAiSave()"
    assert form["autocomplete"] == "off"


def test_tc11_close_button_outside_disabled_fieldset():
    nodes = in_dialog()
    fieldset = next(a for tag, a, _ in nodes if tag == "fieldset")
    assert "disabled" in fieldset
    close = [n for n in nodes if ".close()" in n[1].get("onclick", "")]
    assert len(close) == 1 and not any(tag == "fieldset" for tag, _ in close[0][2])
    msg = next(n for n in nodes if n[1].get("id") == "ktnl_ai_msg")
    assert not any(tag == "fieldset" for tag, _ in msg[2])


def test_tc11_handlers_exist_and_css_keeps_closed_dialog_hidden():
    js = JS.read_text(encoding="utf-8")
    called = set(re.findall(r"(ktnlAi\w+)\(", HTML.read_text(encoding="utf-8")))
    assert called and all(f"function {name}(" in js for name in called)
    css = (HTML.parents[3] / "static" / "css" / "style.css").read_text(encoding="utf-8")
    rule = re.search(r"\.dialog\s*\{([^}]*)\}", css).group(1)
    assert "margin: auto" in rule and "display" not in rule


# ══════════════════════ TC12: JS ══════════════════════

SETUP = """
const dialog = document.getElementById('ktnl_ai_dialog');
dialog.opened = 0; dialog.showModal = () => { dialog.opened++; };
const ai = n => document.getElementById('ktnl_ai_' + n);
const methods = [];
const realFetch = fetch;
fetch = async (u, o) => { methods.push([(o && o.method) || 'GET', u]); return realFetch(u, o); };
const snap = () => ({service: ai('service').value, url: ai('url').value,
  readOnly: ai('url').readOnly, model: ai('model').value, key: ai('key').value,
  hint: ai('key').placeholder, locked: ai('fields').disabled, msg: ai('msg').textContent,
  del: ai('delete').disabled, options: ai('models').children.map(o => o.value)});
const sent = u => requests.filter(r => r.url === u && r.body).map(r => JSON.parse(r.body));
"""


@needs_node
@pytest.mark.parametrize("data,service,url,read_only,hint,delete_off", [
    (info(), "gemini", GEMINI, True, "Để trống là giữ khoá cũ", False),
    (info(OPENAI), "openai", OPENAI, True, "Để trống là giữ khoá cũ", False),
    (info("https://x.test/v1"), "other", "https://x.test/v1", False,
     "Để trống là giữ khoá cũ", False),
    (NONE, "gemini", GEMINI, True, "Nhập khoá API", True),
    (info(source="env"), "gemini", GEMINI, True, "Nhập khoá API", True),
    (info("", source="env"), "other", "", False, "Nhập khoá API", True),
], ids=["gemini", "openai", "khac", "chua-cau-hinh", "env", "env-an-dia-chi"])
def test_tc12_open_fills(data, service, url, read_only, hint, delete_off):
    out = run(SETUP + "await ktnlAiOpen(); return {...snap(), opened: dialog.opened};",
              replies={SETTINGS: [data]})
    assert out["opened"] == 1 and out["locked"] is False
    assert (out["service"], out["url"], out["readOnly"]) == (service, url, read_only)
    assert (out["hint"], out["del"], out["key"]) == (hint, delete_off, "")
    assert out["model"] == data["model"]
    assert ("biến môi trường" in out["msg"]) is (data["source"] == "env")


@needs_node
def test_tc12_save_payload_then_key_cleared_after_close():
    out = run(SETUP + """
await ktnlAiOpen();
ai('key').value = 'khoa-go-vao-123'; ai('model').value = 'm-moi';
await ktnlAiSave();
const after = snap();
ai('key').value = 'go-do';
ktnlAiClosed();
return {after, closed: ai('key').value, methods, sent: sent('/api/ktnl/ai/settings'),
  host: ktnlAiHost, store, html};
""", replies={SETTINGS: [NONE, info(model="m-moi")]})
    assert out["sent"] == [{"url": GEMINI, "key": KEY, "model": "m-moi"}]
    assert out["methods"] == [["GET", SETTINGS], ["POST", SETTINGS]]
    assert out["after"]["key"] == "" and out["after"]["locked"] is False
    assert "Đã lưu" in out["after"]["msg"]
    assert out["closed"] == "" and out["host"] == "generativelanguage.googleapis.com"
    assert KEY not in json.dumps([out["store"], out["html"]])


@needs_node
def test_tc12_save_error_keeps_inputs():
    out = run(SETUP + """
await ktnlAiOpen();
ai('key').value = 'k'; ai('model').value = 'm x';
await ktnlAiSave();
return {...snap(), host: ktnlAiHost};
""", replies={SETTINGS: [NONE, {"__status": 400, "error": "Ô tên mô hình sai."}]})
    assert (out["key"], out["model"], out["locked"]) == ("k", "m x", False)
    assert "Ô tên mô hình sai." in out["msg"] and out["host"] == ""


@needs_node
@pytest.mark.parametrize("service,url,read_only", [
    ("openai", OPENAI, True), ("gemini", GEMINI, True), ("other", "", False)])
def test_tc12_change_service_clears_model_list_and_key(service, url, read_only):
    out = run(SETUP + """
await ktnlAiOpen();
ai('key').value = 'khoa-dich-vu-cu';
await ktnlAiModels();
const listed = snap();
ai('service').value = input.service;
ktnlAiService();
return {listed, after: snap(), sent: sent('/api/ktnl/ai/models')};
""", replies={SETTINGS: [info()], MODELS: [{"models": ["a", "b"]}]}, service=service)
    assert out["listed"]["options"] == ["a", "b"] and "2 mô hình" in out["listed"]["msg"]
    assert out["sent"] == [{"url": GEMINI, "key": "khoa-dich-vu-cu"}]
    after = out["after"]
    assert (after["url"], after["readOnly"]) == (url, read_only)
    assert (after["model"], after["key"], after["options"]) == ("", "", [])


@needs_node
def test_tc12_editing_address_updates_hint_and_clears_list():
    out = run(SETUP + """
await ktnlAiOpen();
await ktnlAiModels();
ai('url').value = 'https://khac.test/v1'; ktnlAiUrlInput();
const other = snap();
ai('url').value = ' https://x.test/v1/ '; ktnlAiUrlInput();
return {other, same: snap()};
""", replies={SETTINGS: [info("https://x.test/v1")], MODELS: [{"models": ["a"]}]})
    assert out["other"]["hint"] == "Nhập khoá API" and out["other"]["options"] == []
    assert out["same"]["hint"] == "Để trống là giữ khoá cũ"


@needs_node
@pytest.mark.parametrize("env", [True, False], ids=["ve-env", "tat"])
def test_tc12_delete(env):
    after = info(source="env") if env else NONE
    out = run(SETUP + """
await ktnlAiOpen();
await ktnlAiDelete();
return {...snap(), methods, sent: sent('/api/ktnl/ai/settings'), host: ktnlAiHost};
""", replies={SETTINGS: [info(), after]})
    assert out["methods"][-1] == ["DELETE", SETTINGS] and out["sent"] == [{}]
    assert out["del"] is True and out["locked"] is False and out["host"] == after["host"]
    assert ("biến môi trường" if env else "đang tắt") in out["msg"]


@needs_node
def test_tc12_forbidden_keeps_fieldset_locked():
    out = run(SETUP + "await ktnlAiOpen(); return snap();",
              replies={SETTINGS: [{"__status": 403, "error": "Chỉ cài đặt AI được trên máy."}]})
    assert out["locked"] is True and out["msg"] == "Chỉ cài đặt AI được trên máy."


@needs_node
def test_tc12_network_error_keeps_fieldset_locked():
    out = run(SETUP + "fetch = async () => { throw new Error('mat mang'); };"
              "await ktnlAiOpen(); return snap();")
    assert out["locked"] is True and "mat mang" in out["msg"]


@needs_node
def test_tc12_late_reply_after_close_is_ignored():
    out = run(SETUP + """
const pending = ktnlAiOpen();
ktnlAiClosed();
await pending;
const stale = {model: ai('model').value, locked: ai('fields').disabled};
await ktnlAiOpen();
ai('key').value = 'k';
const saving = ktnlAiSave();
ktnlAiClosed();
await saving;
return {stale, host: ktnlAiHost, model: ai('model').value, key: ai('key').value};
""", replies={SETTINGS: [info(), info(), info(model="m-moi", host="moi.test")]})
    assert out["stale"] == {"model": "", "locked": True}
    # lưu xong sau khi đóng: vẫn áp máy chủ mới, không điền lại hộp
    assert (out["host"], out["model"], out["key"]) == ("moi.test", "m-cu", "")


@needs_node
def test_tc12_model_names_are_not_parsed_as_html():
    out = run(SETUP + """
await ktnlAiOpen();
await ktnlAiModels();
return {options: snap().options, html};
""", replies={SETTINGS: [info()], MODELS: [{"models": [EVIL]}]})
    assert out["options"] == [EVIL]
    assert not any("<img" in s for s in out["html"])


# ══════════════════════ TC13: nháp được vẽ lại ══════════════════════

DRAFT = SETUP + LOAD + """
const blocks = () => find(els.ktnl_draft_body, n => n.className === 'draft-item');
const part = () => {
  const b = blocks()[0];
  const tags = t => find(b, n => n.tagName === t || n.tag === t);
  const button = text => tags('button').find(n => n.textContent === text);
  return {block: b, box: tags('textarea')[0], ai: button('Nhờ AI viết lại'),
    check: tags('input').find(n => n.type === 'checkbox'),
    ask: tags('input').find(n => n.type === 'text'),
    views: tags('textarea').map(n => n.value)};
};
"""


def draft_replies(**extra):
    return {**replies(section()), **extra}


@needs_node
def test_tc13_rerender_keeps_edit_approval_and_ask():
    out = run(DRAFT + """
const first = part();
const before = !!first.ai;
first.box.value = 'Câu đang sửa'; first.box.listeners.input();
first.check.checked = true; first.check.listeners.change();
await ktnlAiOpen(); ai('key').value = 'k';
await ktnlAiSave();                        // bật AI
const p = part();
const on = {rebuilt: p.block !== first.block, ai: !!p.ai, text: p.box.value,
  checked: p.check.checked};
p.ask.value = 'Viết ngắn'; p.ask.listeners.input();
await ktnlAiSave();                        // đổi máy chủ
const q = part();
const moved = {rebuilt: q.block !== p.block, text: q.box.value, checked: q.check.checked,
  ask: q.ask.value};
await ktnlAiDelete();
return {before, on, moved, off: {ai: !!part().ai, text: part().box.value},
  stored: JSON.stringify(store)};
""", replies=draft_replies(**{SETTINGS: [NONE, info(), info(host="moi.test"), NONE]}))
    assert out["before"] is False
    assert out["on"] == {"rebuilt": True, "ai": True, "text": "Câu đang sửa", "checked": True}
    assert out["moved"] == {"rebuilt": True, "text": "Câu đang sửa", "checked": True,
                            "ask": "Viết ngắn"}
    assert out["off"] == {"ai": False, "text": "Câu đang sửa"}
    assert "Viết ngắn" not in out["stored"]


@needs_node
def test_tc13_ai_reply_after_rerender_is_shown():
    out = run(DRAFT + """
ktnlAiHost = 'cu.test'; ktnlDraftRender('dlnl');
let release;
const inner = fetch;
fetch = (u, o) => u === '/api/ktnl/ai/rewrite'
  ? new Promise(done => { release = () => done(inner(u, o)); }) : inner(u, o);
const first = part();
first.ask.value = 'Gọn hơn'; first.ask.listeners.input();
const waiting = first.ai.listeners.click();
ktnlAiApply('moi.test');
first.block.isConnected = false;           // DOM thật: khối cũ đã bị gỡ
release();
await waiting;
return {views: part().views, ask: part().ask.value};
""", replies=draft_replies(**{REWRITE: [{"text": "Bản AI mới", "warnings": []}]}))
    assert out == {"views": ["Bản gốc", "Bản AI mới"], "ask": "Gọn hơn"}


@needs_node
def test_tc13_same_host_does_not_rerender():
    out = run(DRAFT + """
ktnlAiHost = 'a.test'; ktnlDraftRender('dlnl');
const first = part().block;
ktnlAiApply('a.test');
return part().block === first;
""", replies=draft_replies())
    assert out is True
