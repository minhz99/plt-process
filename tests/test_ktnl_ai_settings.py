"""Nghiệm thu KTNL 1.10.0, cài đặt AI trong app: API (TC1-TC10, TC14). Dịch vụ giả."""
from __future__ import annotations

import json
import logging
import os
import stat

import pytest
import requests

from modules.ktnl import ai_assist
from tests.test_ktnl_ai import PAYLOAD, Reply, answer
from tests.test_ktnl_gp_layouts import make_client

KEY = "khoa-app-BI-MAT-987"
ENV_KEY = "khoa-env-BI-MAT-654"
URL = "https://app.vi-du.test/v1"
ENV_URL = "https://env.vi-du.test/v1"
FORM = {"url": URL, "key": KEY, "model": "mo-hinh-app"}
SETTINGS = "/api/ktnl/ai/settings"
MODELS = "/api/ktnl/ai/models"
FIELDS = {"url", "model", "has_key", "source", "host"}
EMPTY = {"url": "", "model": "", "has_key": False, "source": "", "host": ""}
ENDPOINTS = [("get", SETTINGS), ("post", SETTINGS), ("delete", SETTINGS), ("post", MODELS)]


class Net:
    """Dịch vụ AI giả: ghi lại mọi lời gọi."""

    def __init__(self):
        self.calls = []
        self.models = Reply({"data": [{"id": "m-1"}]})
        self.chat = answer()

    def _go(self, method, url, reply, kwargs):
        self.calls.append((method, url, kwargs))
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def get(self, url, **kwargs):
        return self._go("get", url, self.models, kwargs)

    def post(self, url, **kwargs):
        return self._go("post", url, self.chat, kwargs)


@pytest.fixture(autouse=True)
def net(monkeypatch):
    for name in ("URL", "KEY", "MODEL"):
        monkeypatch.delenv("PLT_KTNL_AI_" + name, raising=False)
    fake = Net()
    monkeypatch.setattr(ai_assist.requests, "get", fake.get)
    monkeypatch.setattr(ai_assist.requests, "post", fake.post)
    return fake


@pytest.fixture
def client():
    return make_client()


def set_env(monkeypatch, url=ENV_URL):
    for name, value in (("URL", url), ("KEY", ENV_KEY), ("MODEL", "mo-hinh-env")):
        monkeypatch.setenv("PLT_KTNL_AI_" + name, value)


def call(client, method, path, body=None, host="localhost:5525", addr="127.0.0.1",
         headers=None, **kw):
    if body is None and method != "get" and "data" not in kw:
        body = FORM
    if body is not None:
        kw["data"] = json.dumps(body)
        kw.setdefault("content_type", "application/json")
    return getattr(client, method)(
        path, headers={"Host": host, **(headers or {})},
        environ_overrides={"REMOTE_ADDR": addr}, **kw)


def save(client, **changes):
    return call(client, "post", SETTINGS, {**FORM, **changes})


def stored():
    try:
        with open(ai_assist.SETTINGS_PATH, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def write(content: bytes):
    with open(ai_assist.SETTINGS_PATH, "wb") as fh:
        fh.write(content)


# ══════════════════════ TC1: lưu, dùng ngay, xoá ══════════════════════

@pytest.mark.parametrize("with_env", [True, False], ids=["co-env", "khong-env"])
def test_tc1_save_use_delete(monkeypatch, client, net, with_env):
    if with_env:
        set_env(monkeypatch)
    assert save(client).status_code == 200
    assert client.get("/api/ktnl/health").get_json()["ai_host"] == "app.vi-du.test"
    assert client.post("/api/ktnl/ai/rewrite", json=PAYLOAD).status_code == 200
    _, url, kwargs = net.calls[-1]
    assert url == URL + "/chat/completions"
    assert kwargs["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert kwargs["json"]["model"] == "mo-hinh-app"

    for _ in range(2):                                   # xoá lần hai vẫn 200
        r = call(client, "delete", SETTINGS, {})
        assert r.status_code == 200
    assert stored() is None
    rewrite = client.post("/api/ktnl/ai/rewrite", json=PAYLOAD)
    if with_env:
        assert r.get_json()["source"] == "env" and rewrite.status_code == 200
        assert net.calls[-1][1] == ENV_URL + "/chat/completions"
        assert net.calls[-1][2]["headers"]["Authorization"] == f"Bearer {ENV_KEY}"
    else:
        assert r.get_json() == EMPTY and rewrite.status_code == 503


def test_tc1_values_are_trimmed_and_slash_removed(client):
    r = save(client, url=f"  {URL}/  ", key=f" {KEY}\n", model=" m ")
    assert r.status_code == 200
    assert json.loads(stored()) == {"url": URL, "key": KEY, "model": "m"}


# ══════════════════════ TC2: 5 trường, không lộ khoá ══════════════════════

def test_tc2_responses_have_five_fields_and_no_key(monkeypatch, client, caplog):
    caplog.set_level(logging.DEBUG)
    set_env(monkeypatch)
    responses = [call(client, "get", SETTINGS), save(client), call(client, "get", SETTINGS),
                 call(client, "delete", SETTINGS, {})]
    for r in responses:
        assert r.status_code == 200 and set(r.get_json()) == FIELDS
        text = r.get_data(as_text=True)
        assert KEY not in text and ENV_KEY not in text
    assert responses[1].get_json() == {"url": URL, "model": "mo-hinh-app", "has_key": True,
                                       "source": "app", "host": "app.vi-du.test"}
    assert responses[0].get_json()["source"] == "env"
    assert KEY not in caplog.text and ENV_KEY not in caplog.text


def test_tc2_env_url_with_password_is_not_returned(monkeypatch, client):
    set_env(monkeypatch, "https://ten:matkhau@env.vi-du.test/v1")
    r = call(client, "get", SETTINGS)
    assert r.get_json()["url"] == "" and r.get_json()["has_key"] is True
    assert "matkhau" not in r.get_data(as_text=True)


@pytest.mark.parametrize("error", [
    requests.ConnectionError("loi " + KEY), requests.Timeout(KEY),
    ValueError(KEY), RuntimeError(KEY)], ids=["mang", "timeout", "gia-tri", "la"])
def test_tc2_network_error_never_leaks_key(client, net, caplog, error):
    caplog.set_level(logging.DEBUG)
    net.models = error
    r = call(client, "post", MODELS)
    assert r.status_code == 502 and r.get_json()["error"]
    assert KEY not in r.get_data(as_text=True) and KEY not in caplog.text


@pytest.mark.parametrize("method,target", [("post", "replace"), ("delete", "remove")])
def test_tc2_write_error_never_leaks_key(monkeypatch, client, caplog, method, target):
    assert save(client).status_code == 200
    before = stored()
    caplog.set_level(logging.DEBUG)

    def boom(*args, **kwargs):
        raise PermissionError(f"khong ghi duoc {KEY}")

    with monkeypatch.context() as m:
        m.setattr(ai_assist.os, target, boom)
        if target == "replace":
            r = call(client, method, SETTINGS, {**FORM, "model": "moi"})
        else:
            r = call(client, method, SETTINGS, {})
    assert r.status_code == 500 and "Không ghi được" in r.get_json()["error"]
    assert KEY not in r.get_data(as_text=True) and KEY not in caplog.text
    assert stored() == before


# ══════════════════════ TC3: file hỏng ══════════════════════

def blob(**changes):
    return json.dumps({**FORM, **changes}).encode()


BROKEN = {
    "rong": b"", "json-hong": b"{", "khong-utf8": b"\xff\xfe\x00", "mang": b"[1,2,3]",
    "so": b"5", "thieu-truong": json.dumps({"url": URL, "key": KEY}).encode(),
    "sai-kieu": blob(model=3), "null": blob(key=None), "http-ngoai": blob(url="http://x.test/v1"),
    "khoa-rong": blob(key=""), "long-sau": b"[" * 100000,
}


@pytest.mark.parametrize("content", [None, *BROKEN.values()], ids=["khong-co", *BROKEN])
@pytest.mark.parametrize("with_env", [True, False], ids=["co-env", "khong-env"])
def test_tc3_bad_file_is_unconfigured(monkeypatch, client, content, with_env):
    if content is not None:
        write(content)
    if with_env:
        set_env(monkeypatch)
    r = call(client, "get", SETTINGS)
    assert r.status_code == 200
    assert r.get_json()["source"] == ("env" if with_env else "")
    health = client.get("/api/ktnl/health")
    assert health.status_code == 200
    assert health.get_json()["ai_host"] == ("env.vi-du.test" if with_env else "")


def test_tc3_path_is_a_directory(client):
    os.mkdir(ai_assist.SETTINGS_PATH)
    assert call(client, "get", SETTINGS).get_json() == EMPTY
    assert save(client).status_code == 500
    assert call(client, "delete", SETTINGS, {}).status_code == 500


# ══════════════════════ TC4: quyền file, ghi nguyên tử ══════════════════════

@pytest.mark.skipif(os.name != "posix", reason="quyền POSIX")
def test_tc4_file_and_folder_permissions(monkeypatch, client, tmp_path):
    path = tmp_path / "moi" / "ktnl_ai.json"
    monkeypatch.setattr(ai_assist, "SETTINGS_PATH", str(path))
    assert save(client).status_code == 200
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    path.chmod(0o644)                                    # ghi đè vẫn về 0600
    assert save(client, model="khac").status_code == 200
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_tc4_failed_replace_keeps_old_file_and_no_temp(monkeypatch, client, tmp_path):
    folder = tmp_path / "cfg"
    monkeypatch.setattr(ai_assist, "SETTINGS_PATH", str(folder / "ktnl_ai.json"))
    assert save(client).status_code == 200
    before = stored()

    def boom(*args):
        raise OSError("day dia")

    with monkeypatch.context() as m:
        m.setattr(ai_assist.os, "replace", boom)
        assert save(client, model="moi").status_code == 500
    assert stored() == before and os.listdir(folder) == ["ktnl_ai.json"]


@pytest.mark.parametrize("name,env,want", [
    ("posix", {}, "~/.config"),
    ("nt", {"LOCALAPPDATA": "/du-lieu"}, "/du-lieu"),
    ("nt", {}, "~/AppData/Local"),
], ids=["posix", "windows", "windows-thieu-bien"])
def test_default_settings_path(monkeypatch, name, env, want):
    with monkeypatch.context() as m:
        m.delenv("LOCALAPPDATA", raising=False)
        for k, v in env.items():
            m.setenv(k, v)
        m.setattr(ai_assist.os, "name", name)
        got = ai_assist._default_settings_path()
    assert os.path.normpath(got) == os.path.normpath(
        os.path.join(os.path.expanduser(want), "plt-process", "ktnl_ai.json"))


# ══════════════════════ TC5, TC6: khoá để trống ══════════════════════

@pytest.mark.parametrize("new_url", [
    URL, URL + "/", "https://app.vi-du.test/khac/v2", "https://app.vi-du.test:443/v1",
    "https://APP.vi-du.test/v1"])
def test_tc5_blank_key_kept_for_same_origin(client, net, new_url):
    assert save(client).status_code == 200
    r = call(client, "post", MODELS, {"url": new_url, "key": "  "})
    assert r.status_code == 200
    assert net.calls[-1][2]["headers"]["Authorization"] == f"Bearer {KEY}"
    assert save(client, url=new_url, key="", model="moi").status_code == 200
    assert json.loads(stored())["key"] == KEY


@pytest.mark.parametrize("saved,new_url", [
    (URL, "http://localhost/v1"), (URL, "https://khac.vi-du.test/v1"),
    (URL, "https://app.vi-du.test:8443/v1"), (URL, "https://app.vi-du.test.evil.test/v1"),
    ("http://localhost:11434/v1", "https://localhost:11434/v1"),
    ("http://localhost:11434/v1", "http://127.0.0.1:11434/v1"),
    ("http://localhost:11434/v1", "http://localhost:11435/v1"),
], ids=["scheme-host", "host", "cong", "hau-to", "scheme", "ip", "cong-local"])
@pytest.mark.parametrize("path", [SETTINGS, MODELS], ids=["settings", "models"])
def test_tc5_other_origin_needs_key_again(client, net, saved, new_url, path):
    assert save(client, url=saved).status_code == 200
    before = stored()
    r = call(client, "post", path, {"url": new_url, "key": "", "model": "m"})
    assert r.status_code == 400 and "nhập lại khoá" in r.get_json()["error"]
    assert stored() == before and net.calls == []


@pytest.mark.parametrize("url", [ENV_URL, URL], ids=["cung-dia-chi-env", "khac"])
@pytest.mark.parametrize("path", [SETTINGS, MODELS], ids=["settings", "models"])
def test_tc6_env_key_is_never_reused(monkeypatch, client, net, url, path):
    set_env(monkeypatch)
    r = call(client, "post", path, {"url": url, "key": "", "model": "m"})
    assert r.status_code == 400 and r.get_json()["error"] == "Hãy nhập khoá API."
    assert stored() is None and net.calls == []


# ══════════════════════ TC7: giá trị bị từ chối ══════════════════════

BAD_URLS = [
    "", "   ", "http://app.vi-du.test/v1", "http://localhost.evil.test/v1", "ftp://x.test",
    "app.vi-du.test/v1", "https://", "https://ten:mk@x.test/v1", "https://ten@x.test/v1",
    "https://x.test/v1?a=1", "https://x.test/v1?", "https://x.test/v1#a", "https://x.test/v1#",
    "https://x.test\\@evil.test", "https://x.test:99999/v1", "https://x.test:abc/v1",
    "https://[sai", "https://x.test/a b", "https://x.test/a\nb", "https://dịch.test/v1",
    "https://x.test/" + "a" * (501 - len("https://x.test/")),
]


@pytest.mark.parametrize("url", BAD_URLS)
@pytest.mark.parametrize("path", [SETTINGS, MODELS], ids=["settings", "models"])
def test_tc7_bad_url(client, net, url, path):
    r = call(client, "post", path, {**FORM, "url": url})
    assert r.status_code == 400 and "địa chỉ" in r.get_json()["error"]
    assert KEY not in r.get_data(as_text=True)
    assert stored() is None and net.calls == []


BAD_VALUES = ["", "   ", "co khoang trang", "hai\ndong", "a\r\nX-Evil: 1", "a\tb", "khoá-việt",
              "a\x00b", "\ud800"]


@pytest.mark.parametrize("field,value", [
    *[("key", v) for v in BAD_VALUES], *[("model", v) for v in BAD_VALUES],
    ("key", "k" * 501), ("model", "m" * 201)])
def test_tc7_bad_key_or_model(client, net, field, value):
    r = save(client, **{field: value})
    assert r.status_code == 400 and r.get_json()["error"]
    if value.strip():
        assert value not in r.get_json()["error"]
    assert stored() is None and net.calls == []


@pytest.mark.parametrize("field,limit", [("url", 500), ("key", 500), ("model", 200)])
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_tc7_length_boundaries(client, field, limit, delta):
    n = limit + delta
    value = ("https://x.test/" + "a" * (n - 15)) if field == "url" else "a" * n
    assert len(value) == n
    assert save(client, **{field: value}).status_code == (400 if delta > 0 else 200)


@pytest.mark.parametrize("url", ["http://localhost:11434/v1", "http://127.0.0.1/v1",
                                 "http://[::1]:8080/v1", "https://x.test:8443"])
def test_tc7_local_http_and_custom_port_accepted(client, url):
    assert save(client, url=url).status_code == 200


@pytest.mark.parametrize("raw", ["[]", '"chuoi"', "5", "null", "{", ""])
@pytest.mark.parametrize("path", [SETTINGS, MODELS], ids=["settings", "models"])
def test_tc7_body_must_be_object(client, net, raw, path):
    r = call(client, "post", path, data=raw, content_type="application/json")
    assert r.status_code == 400 and "đối tượng JSON" in r.get_json()["error"]
    assert stored() is None and net.calls == []


@pytest.mark.parametrize("path", [SETTINGS, MODELS], ids=["settings", "models"])
def test_tc7_deeply_nested_body_is_rejected_as_400(client, net, path):
    r = call(client, "post", path, data="[" * 100000, content_type="application/json")
    assert r.status_code == 400
    assert r.headers["Cache-Control"] == "no-store"
    assert stored() is None and net.calls == []


@pytest.mark.parametrize("field", ["url", "key", "model"])
@pytest.mark.parametrize("value", [1, True, ["a"], {"a": 1}])
def test_tc7_wrong_type(client, net, field, value):
    r = save(client, **{field: value})
    assert r.status_code == 400 and field in r.get_json()["error"]
    assert stored() is None and net.calls == []


@pytest.mark.parametrize("field", ["url", "key", "model"])
@pytest.mark.parametrize("body", ["thieu", "null"])
def test_tc7_missing_or_null_is_blank(client, field, body):
    form = dict(FORM)
    if body == "null":
        form[field] = None
    else:
        del form[field]
    r = call(client, "post", SETTINGS, form)
    assert r.status_code == 400 and r.get_json()["error"].startswith("Hãy nhập")


# ══════════════════════ TC8: từ chối 403 ══════════════════════

FORBIDDEN = {
    "lan": {"addr": "192.168.1.20"}, "lan-mapped": {"addr": "::ffff:192.168.1.20"},
    "addr-rong": {"addr": ""}, "addr-sai": {"addr": "localhost"},
    "host-la": {"host": "evil.test"}, "host-lan": {"host": "192.168.1.5:5525"},
    "host-hau-to": {"host": "localhost.evil.test"}, "host-sai": {"host": "[sai"},
    "origin-la": {"headers": {"Origin": "http://evil.test"}},
    "origin-cong": {"headers": {"Origin": "http://localhost:3000"}},
    "origin-null": {"headers": {"Origin": "null"}},
    "origin-scheme": {"headers": {"Origin": "file://localhost:5525"}},
    "origin-ten-khac": {"headers": {"Origin": "http://127.0.0.1:5525"}},
    "xff": {"addr": "192.168.1.20", "headers": {"X-Forwarded-For": "127.0.0.1",
                                                "Forwarded": "for=127.0.0.1",
                                                "X-Real-IP": "127.0.0.1"}},
}


@pytest.mark.parametrize("case", FORBIDDEN)
@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_tc8_forbidden(client, net, method, path, case):
    assert save(client).status_code == 200
    before = stored()
    r = call(client, method, path, None if method == "get" else {**FORM, "model": "x"},
             **FORBIDDEN[case])
    assert r.status_code == 403 and "http://localhost:5525" in r.get_json()["error"]
    assert r.headers["Cache-Control"] == "no-store"
    assert set(r.get_json()) == {"error"}
    assert stored() == before and net.calls == []


@pytest.mark.parametrize("ctype", ["text/plain", "application/x-www-form-urlencoded",
                                   "multipart/form-data", None])
@pytest.mark.parametrize("method,path", ENDPOINTS[1:])
def test_tc8_non_json_is_forbidden(client, net, method, path, ctype):
    assert save(client).status_code == 200
    before = stored()
    r = call(client, method, path, data=json.dumps({**FORM, "model": "x"}), content_type=ctype)
    assert r.status_code == 403 and "application/json" in r.get_json()["error"]
    assert r.headers["Cache-Control"] == "no-store"
    assert stored() == before and net.calls == []


# ══════════════════════ TC9: được nhận, no-store ══════════════════════

ALLOWED = {
    "localhost": {}, "127": {"host": "127.0.0.1:5525"},
    "ipv6": {"host": "[::1]:5525", "addr": "::1"}, "mapped": {"addr": "::ffff:127.0.0.1"},
    "origin": {"headers": {"Origin": "http://localhost:5525"}},
    "origin-hoa": {"headers": {"Origin": "http://LocalHost:5525"}},
    "origin-https": {"headers": {"Origin": "https://localhost:5525"}},
}


@pytest.mark.parametrize("case", ALLOWED)
@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_tc9_allowed(client, method, path, case):
    r = call(client, method, path, **ALLOWED[case])
    assert r.status_code == 200, r.get_json()
    assert r.headers["Cache-Control"] == "no-store"


def test_tc9_charset_content_type_and_error_no_store(client):
    r = call(client, "post", SETTINGS, data=json.dumps(FORM),
             content_type="application/json; charset=utf-8")
    assert r.status_code == 200
    bad = save(client, url="x")
    assert bad.status_code == 400 and bad.headers["Cache-Control"] == "no-store"


def test_tc9_health_and_rewrite_still_work_from_lan(client):
    assert save(client).status_code == 200
    lan = {"environ_overrides": {"REMOTE_ADDR": "192.168.1.20"},
           "headers": {"Host": "192.168.1.5:5525", "Origin": "http://192.168.1.5:5525"}}
    assert client.get("/api/ktnl/health", **lan).get_json()["ai_host"] == "app.vi-du.test"
    assert client.post("/api/ktnl/ai/rewrite", json=PAYLOAD, **lan).status_code == 200


# ══════════════════════ TC10: danh sách mô hình ══════════════════════

def test_tc10_list_cleaned_and_request_safe(client, net):
    net.models = Reply({"data": [
        {"id": "models/gemini-a"}, {"id": "gemini-a"}, {"id": "b"}, {"id": "b"}, {"id": 5},
        {"id": None}, {}, "chuoi", None, {"id": ""}, {"id": "models/"}, {"id": "co cach"},
        {"id": "việt"}, {"id": "x" * 200}, {"id": "y" * 201}, {"id": "c"}]})
    r = call(client, "post", MODELS, {"url": URL + "/", "key": KEY})
    assert r.status_code == 200
    assert r.get_json() == {"models": ["gemini-a", "b", "x" * 200, "c"]}
    (method, url, kwargs), = net.calls
    assert (method, url) == ("get", URL + "/models")
    assert kwargs["allow_redirects"] is False and kwargs["timeout"] == (10, 30)
    assert kwargs["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert stored() is None


@pytest.mark.parametrize("count,want", [(499, 499), (500, 500), (501, 500)])
def test_tc10_limit(client, net, count, want):
    net.models = Reply({"data": [{"id": f"m{i}"} for i in range(count)]})
    assert len(call(client, "post", MODELS).get_json()["models"]) == want


@pytest.mark.parametrize("reply", [
    *[Reply({}, code) for code in (201, 302, 400, 401, 403, 404, 429, 500)],
    requests.Timeout(), requests.ConnectionError(), Reply(ValueError("x")), Reply({}),
    Reply([]), Reply(None), Reply({"data": None}), Reply({"data": {"id": "a"}}),
    Reply({"data": []}), Reply({"data": [{"id": "co cach"}]})])
def test_tc10_errors_are_502_in_vietnamese(client, net, reply):
    net.models = reply
    r = call(client, "post", MODELS)
    assert r.status_code == 502 and r.headers["Cache-Control"] == "no-store"
    message = r.get_json()["error"]
    assert any(ord(c) > 127 for c in message) and KEY not in message


def test_tc10_code_400_message_shared_with_rewrite(client, net):
    net.models = net.chat = Reply({}, 400)
    assert save(client).status_code == 200
    for r in (call(client, "post", MODELS),
              client.post("/api/ktnl/ai/rewrite", json=PAYLOAD)):
        assert r.status_code == 502
        assert "mã 400" in r.get_json()["error"] and "khoá API" in r.get_json()["error"]


# ══════════════════════ TC14 ══════════════════════

def test_tc14_version(client):
    assert client.get("/api/ktnl/health").get_json()["version"] == "1.15.0"
