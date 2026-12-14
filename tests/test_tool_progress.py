"""Nghiệm thu PltProgress (TC8-TC19)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = ROOT / "static" / "js"
TP = JS_DIR / "tool_progress.js"
BUNDLES = ROOT / "templates" / "components" / "scripts" / "tool_bundles.html"
CSS = ROOT / "static" / "css" / "style.css"

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="không có node")


def _read(p):
    return Path(p).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def client():
    from app import app
    return app.test_client()


# ---------- tĩnh ----------
def test_tc8_bundle_order():
    srcs = re.findall(r"js/[\w./-]+\.js", _read(BUNDLES))
    assert srcs.count("js/tool_progress.js") == 1
    assert srcs[0] == "js/tool_progress.js"


def test_tc9_tool_progress_static():
    s = _read(TP)
    for k in ["PltProgress", "XMLHttpRequest", "upload", "progress", "Failed to fetch",
              "request", "create", "bind", "runQueue", "overallPercent",
              "estimateProcessing", "estimateMs", "parseFilename", "formatBytes"]:
        assert k in s, k
    assert not re.search(r"^(?:const|let)\s", s, re.M)


def test_tc10_css():
    s = _read(CSS)
    for k in [".plt-progress", ".plt-progress-fill",
              ".plt-progress.is-indeterminate .plt-progress-fill",
              "@keyframes plt-progress-indeterminate"]:
        assert k in s, k
    assert s.count("{") == s.count("}")


OFFICE_IDS = ["office-pdf-dropzone", "office-pdf-file-list", "office-pdf-progress",
              "btn-office-download-all-pdf", "btn-office-clear-pdf",
              "office-scan-dropzone", "office-scan-file-list", "office-scan-progress",
              "btn-office-download-all-scan", "btn-office-clear-scan",
              "office-to-zip-progress", "btn-office-download-all-to-zip",
              "office-to-doc-progress"]


def test_tc11_office_page(client):
    r = client.get("/office")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    for i in OFFICE_IDS:
        assert f'id="{i}"' in html, i
    m = re.search(r'<input[^>]*id="office-pdf-input"[^>]*>', html, re.S)
    assert m
    tag = m.group(0)
    assert re.search(r"\bmultiple\b", tag)
    assert ".docx" in tag and ".doc" in tag
    ids = re.findall(r'\sid="((?:btn-)?office-[^"]*)"', html)
    dup = {i for i in ids if ids.count(i) > 1}
    assert not dup, dup


def test_tc12_office_converter_static():
    s = _read(JS_DIR / "office_converter.js")
    for k in ["'/api/office/bundle'", "PltProgress.request", "officeBatchRun",
              "officeBatchDownloadAll", "'/api/office/docx-to-pdf'",
              "'/api/office/pdf-to-scan'", "'/api/office/to-zip'",
              "append('file'", "append('files'", "initDocxToPdfListeners",
              "initPdfToScanListeners", "DOMContentLoaded"]:
        assert k in s, k


def test_tc13_other_tools_static():
    for f in ["word_translate.js", "pdf_splitter.js", "image_editor.js"]:
        assert "PltProgress." in _read(JS_DIR / f), f
    assert "setInterval" not in _read(JS_DIR / "pdf_splitter.js")
    assert "typeof PltProgress" in _read(JS_DIR / "ktnl_handler.js")
    assert "typeof PltProgress" in _read(
        ROOT / "templates" / "components" / "workspaces" / "kew.html")


def test_tc14_hosts_present(client):
    k = client.get("/ktnl").get_data(as_text=True)
    assert 'id="ktnl_progress_bar"' in k and 'id="ktnl_gp_progress_bar"' in k
    h = client.get("/").get_data(as_text=True)
    for i in ["ei-progress", "ei-docx-progress", "kew-word-progress"]:
        assert f'id="{i}"' in h, i


# ---------- hành vi JS ----------
RUNNER = r"""
const vm = require('vm'), fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const ctx = { Blob, console, setTimeout, clearTimeout, setInterval, clearInterval, Promise, JSON, Date, Math, Object, Error, TypeError };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(input.js, 'utf8'), ctx);
Promise.resolve(vm.runInContext(input.expr, ctx)).then(
  v => process.stdout.write(JSON.stringify(v === undefined ? null : v)),
  e => { console.error(String(e && e.stack || e)); process.exit(1); });
"""


def run_js(expr):
    r = subprocess.run([NODE, "-e", RUNNER], input=json.dumps({"js": str(TP), "expr": expr}),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_tc15_overall_percent():
    out = run_js("""[PltProgress.overallPercent('upload',0.5), PltProgress.overallPercent('process',0),
      PltProgress.overallPercent('process',1), PltProgress.overallPercent('download',1),
      PltProgress.overallPercent('done',0), PltProgress.overallPercent('upload',2),
      PltProgress.overallPercent('upload',-1), PltProgress.overallPercent('zzz',0.5)]""")
    assert out == [20, 40, 90, 100, 100, 40, 0, 0]


@needs_node
def test_tc16_estimates():
    out = run_js("""(function(){
      const v=[0,100,500,1000,5000,20000,100000,1e7].map(t=>PltProgress.estimateProcessing(t,8000));
      return {v, z:PltProgress.estimateProcessing(1000,0), a:PltProgress.estimateMs(0), b:PltProgress.estimateMs(1e12)};})()""")
    v = out["v"]
    assert all(v[i] <= v[i + 1] for i in range(len(v) - 1))
    assert max(v) <= 0.95 and v[-1] == 0.95
    assert 0 < out["z"] <= 0.95
    assert out["a"] >= 2000
    assert out["b"] == 120000


@needs_node
def test_tc17_parse_filename():
    out = run_js("""[PltProgress.parseFilename("attachment; filename=abc.pdf; filename*=UTF-8''B%C3%A1o%20c%C3%A1o.pdf",'x'),
      PltProgress.parseFilename('attachment; filename="a.zip"','x'),
      PltProgress.parseFilename('','x'), PltProgress.parseFilename(null,'x'),
      PltProgress.parseFilename("attachment; filename*=UTF-8''%E0%A4%A",'fb')]""")
    assert out[:4] == ["Báo cáo.pdf", "a.zip", "x", "x"]
    assert out[4] == "fb"


@needs_node
def test_tc18_runqueue_isolates_errors():
    out = run_js("""(async function(){
      let calls=0, last=null;
      const res = await PltProgress.runQueue([1,2,3], async (it)=>{calls++; if(it===2) throw new Error('boom'); return it*10;},
        {onUpdate:(d,t)=>{last=[d,t];}});
      return {calls, last, ok:res.map(r=>r.ok), items:res.map(r=>r.item), err:String(res[1].error)};})()""")
    assert out["calls"] == 3
    assert out["last"] == [3, 3]
    assert out["ok"] == [True, False, True]
    assert out["items"] == [1, 2, 3]
    assert "boom" in out["err"]


XHR = r"""
function mkXhr(mode){
  const x = { upload:{}, readyState:0, status:200, statusText:'OK', response:null,
    open(){}, setRequestHeader(){}, getResponseHeader(n){ return n==='X-Test' ? 'val' : null; },
    send(){ setTimeout(()=>{
      if (mode==='err') { x.onerror(); return; }
      x.upload.onprogress({lengthComputable:true, loaded:50, total:100});
      x.upload.onprogress({lengthComputable:true, loaded:100, total:100});
      x.upload.onload();
      setTimeout(()=>{
        if (mode==='400') { x.status=400; x.statusText='Bad'; x.response=new Blob([JSON.stringify({error:'bad'})]); }
        else { x.response = new Blob(['hello']); x.onprogress({lengthComputable:true, loaded:5, total:10}); x.onprogress({lengthComputable:true, loaded:10, total:10}); }
        x.onload();
      }, 20);
    }, 5); } };
  return x;
}
"""


def _xhr_expr(mode, body):
    return f"""(async function(){{
      {XHR}
      let last; XMLHttpRequest = function(){{ return (last = mkXhr('{mode}')); }};
      {body}
    }})()"""


@needs_node
def test_tc19_xhr_success():
    out = run_js(_xhr_expr("ok", """
      const ev=[]; 
      const r = await PltProgress.request('/x',{method:'POST', body:null, onProgress:i=>{ev.push([i.phase,i.percent]); if(ev.length==1) throw new Error('ignored');}});
      const b = await r.blob();
      return {ev, ok:r.ok, h:r.headers.get('X-Test'), same: b === last.response, txt: await r.text()};"""))
    phases = []
    for p, _ in out["ev"]:
        if not phases or phases[-1] != p:
            phases.append(p)
    assert phases == ["upload", "process", "download", "done"]
    pcts = [p for _, p in out["ev"]]
    assert pcts == sorted(pcts)
    assert out["ok"] is True and out["h"] == "val"
    assert out["txt"] == "hello"
    assert out["same"] is True


@needs_node
def test_tc19_xhr_400():
    out = run_js(_xhr_expr("400", """
      const r = await PltProgress.request('/x',{body:null});
      return {ok:r.ok, status:r.status, j: await r.json()};"""))
    assert out["ok"] is False and out["status"] == 400
    assert out["j"] == {"error": "bad"}


@needs_node
def test_tc19_xhr_network_error():
    out = run_js(_xhr_expr("err", """
      try { await PltProgress.request('/x',{body:null}); return 'resolved'; }
      catch(e){ return String(e.message); }"""))
    assert "Failed to fetch" in out


# ---------- vòng 2 ----------
FAKE_DOC = r"""
function mkEl(){
  const cls = new Set();
  const el = { style:{}, attrs:{}, children:[], innerHTML:'', textContent:'',
    classList:{ add:c=>cls.add(c), remove:c=>cls.delete(c), contains:c=>cls.has(c) },
    setAttribute(k,v){ el.attrs[k]=String(v); }, appendChild(c){ el.children.push(c); return c; } };
  Object.defineProperty(el,'className',{ set(v){ cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach(c=>cls.add(c)); }, get(){ return [...cls].join(' '); } });
  return el;
}
document = { createElement: mkEl, getElementById: ()=>null };
const host = mkEl();
const c = PltProgress.create(host);
const root = host.children[0];
const fill = root.children[1].children[0];
const text = root.children[0].children[0];
"""


def _ctl(body):
    return run_js("(function(){" + FAKE_DOC + body + "})()")


@needs_node
def test_v2_tc1_fail_clears_done():
    out = _ctl("""c.update({phase:'done', percent:100});
      const before = root.classList.contains('is-done');
      c.fail('Thất bại');
      return {before, done:root.classList.contains('is-done'), err:root.classList.contains('is-error'), t:text.textContent};""")
    assert out["before"] is True
    assert out["done"] is False and out["err"] is True and out["t"] == "Thất bại"


@needs_node
def test_v2_tc2_fail_percent():
    out = _ctl("""c.set(30); c.fail('x', 55);
      const a = {w:fill.style.width, n:root.attrs['aria-valuenow'], e:root.classList.contains('is-error'), d:root.classList.contains('is-done')};
      c.fail('y', 250); const w2 = fill.style.width;
      c.fail('z', -5); const w3 = fill.style.width;
      c.fail('k', 40); c.fail('z'); const w4 = fill.style.width;
      return {a, w2, w3, w4, t:text.textContent};""")
    assert out["a"] == {"w": "55%", "n": "55", "e": True, "d": False}
    assert out["w2"] == "100%"
    assert out["w3"] == "0%"
    assert out["w4"] == "40%" and out["t"] == "z"


@needs_node
def test_v2_tc3_recover_after_fail():
    out = _ctl("""c.fail('lỗi'); c.set(10);
      const a = {e:root.classList.contains('is-error'), d:root.classList.contains('is-done')};
      c.fail('lỗi'); c.done();
      const b = {e:root.classList.contains('is-error'), d:root.classList.contains('is-done')};
      return {a,b};""")
    assert out["a"] == {"e": False, "d": False}
    assert out["b"] == {"e": False, "d": True}


@needs_node
def test_v2_tc5a_readystate2_without_upload():
    out = run_js("""(async function(){
      let last;
      XMLHttpRequest = function(){ const x = { readyState:0, status:200, statusText:'OK', response:null,
        open(){}, setRequestHeader(){}, getResponseHeader(){ return null; },
        send(){ setTimeout(()=>{ x.readyState=2; x.onreadystatechange();
          setTimeout(()=>{ x.response=new Blob(['a']); x.readyState=4; x.onload(); }, 10); }, 5); } };
        return (last = x); };
      const ph=[]; await PltProgress.request('/x',{body:null,onProgress:i=>ph.push(i.phase)});
      return ph; })()""")
    assert "process" in out and "done" in out
    assert out.index("process") < out.index("done")


@needs_node
def test_v2_tc5b_process_emitted_once():
    out = run_js("""(async function(){
      XMLHttpRequest = function(){ const x = { upload:{}, readyState:0, status:200, statusText:'OK', response:null,
        open(){}, setRequestHeader(){}, getResponseHeader(){ return null; },
        send(){ setTimeout(()=>{ x.upload.onload(); x.readyState=2; x.onreadystatechange();
          setTimeout(()=>{ x.response=new Blob(['a']); x.readyState=4; x.onload(); }, 10); }, 5); } };
        return x; };
      const ev=[]; await PltProgress.request('/x',{body:null,onProgress:i=>ev.push([i.phase,i.fraction])});
      return ev; })()""")
    zero = [e for e in out if e[0] == "process" and e[1] == 0]
    assert len(zero) == 1


def test_v2_tc6_static():
    assert "!xhr.upload" not in _read(TP)
    oc = _read(JS_DIR / "office_converter.js")
    for k in ["officeToDocHideTimer", "clearTimeout(officeToDocHideTimer",
              "parseFilename(response.headers.get('Content-Disposition')"]:
        assert k in oc, k
    assert not re.search(r"filename\[\^;=\\n\]\*=", oc)
    assert "progressDiv" not in _read(JS_DIR / "word_translate.js")
