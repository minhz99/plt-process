import io
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

import pytest
from flask import Flask

from modules.office import docx_to_pdf as d2p
from modules.office.office_api import office_bp

ROOT = Path(__file__).resolve().parent.parent


def _mk(tmp_path, name='a.docx'):
    p = tmp_path / name
    p.write_bytes(b'fake word bytes')
    return p


def _fake_word(monkeypatch, export_raises=False, sec_raises=False,
               dispatchex_raises=False, content=b'%PDF'):
    state = {'quit': 0, 'close': 0, 'uninit': 0, 'fmt': None,
             'events': [], 'open_args': None, 'open_kwargs': None,
             'sec_at_open': None, 'open_called': 0,
             'dispatchex': [], 'dispatch': 0}

    class Doc:
        def ExportAsFixedFormat(self, OutputFileName, ExportFormat):
            state['fmt'] = ExportFormat
            if export_raises:
                raise RuntimeError('export boom')
            Path(OutputFileName).write_bytes(content)

        def Close(self, SaveChanges=0):
            state['close'] += 1

    class Docs:
        def __init__(self, app):
            self.app = app

        def Open(self, *a, **k):
            state['open_called'] += 1
            state['events'].append('open')
            state['open_args'] = a
            state['open_kwargs'] = k
            state['sec_at_open'] = self.app._sec
            return Doc()

    class App:
        Visible = True
        DisplayAlerts = 1
        _sec = None

        def __init__(self):
            self.Documents = Docs(self)

        @property
        def AutomationSecurity(self):
            return self._sec

        @AutomationSecurity.setter
        def AutomationSecurity(self, v):
            if sec_raises:
                raise RuntimeError('sec boom')
            state['events'].append('sec')
            self._sec = v

        def Quit(self):
            state['quit'] += 1

    def dispatch_ex(name):
        state['dispatchex'].append(name)
        if dispatchex_raises:
            raise OSError('no word')
        return App()

    def dispatch(name):
        state['dispatch'] += 1
        raise AssertionError('Dispatch must not be used')

    pc = types.ModuleType('pythoncom')
    pc.CoInitialize = lambda: None
    pc.CoUninitialize = lambda: state.__setitem__('uninit', state['uninit'] + 1)
    w32 = types.ModuleType('win32com')
    client = types.ModuleType('win32com.client')
    client.Dispatch = dispatch
    client.DispatchEx = dispatch_ex
    w32.client = client
    monkeypatch.setitem(sys.modules, 'pythoncom', pc)
    monkeypatch.setitem(sys.modules, 'win32com', w32)
    monkeypatch.setitem(sys.modules, 'win32com.client', client)
    return state


def _unavail(*a, **k):
    raise d2p.BackendUnavailableError('no word')


# TC1
def test_word_com_happy(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch)
    src = _mk(tmp_path)
    out = d2p.convert_docx_to_pdf(src)
    assert Path(out) == (tmp_path / 'a.pdf').resolve()
    assert Path(out).exists()
    assert st['fmt'] == 17
    assert st['close'] == 1 and st['quit'] == 1 and st['uninit'] == 1
    assert st['dispatchex'] == ['Word.Application'] and st['dispatch'] == 0


# TC2
def test_word_com_error_still_quits(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch, export_raises=True)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    with pytest.raises(d2p.DocxToPdfError) as ei:
        d2p.convert_docx_to_pdf(_mk(tmp_path))
    assert not isinstance(ei.value, d2p.BackendUnavailableError)
    assert st['quit'] == 1 and st['uninit'] == 1


# TC3
def test_libreoffice_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(d2p, '_convert_with_word', _unavail)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: '/usr/bin/soffice')
    calls = {}

    def fake_run(cmd, **kw):
        calls['cmd'] = cmd
        calls['kw'] = kw
        outdir = cmd[cmd.index('--outdir') + 1]
        (Path(outdir) / 'a.pdf').write_bytes(b'%PDF-lo')
        return subprocess.CompletedProcess(cmd, 0, b'', b'')

    monkeypatch.setattr(d2p.subprocess, 'run', fake_run)
    out = d2p.convert_docx_to_pdf(_mk(tmp_path), tmp_path / 'o.pdf')
    assert Path(out).read_bytes() == b'%PDF-lo'
    for tok in ('--headless', '--convert-to', 'pdf', '--outdir'):
        assert tok in calls['cmd']
    assert 'timeout' in calls['kw']


# TC4
def test_find_soffice(tmp_path, monkeypatch):
    monkeypatch.setattr(d2p.shutil, 'which', lambda n: None)
    fake = tmp_path / 'soffice.exe'
    fake.write_text('x')
    monkeypatch.setattr(d2p, 'WINDOWS_SOFFICE_PATHS', (str(tmp_path / 'nope'), str(fake)))
    assert d2p._find_soffice() == str(fake)
    monkeypatch.setattr(d2p, 'WINDOWS_SOFFICE_PATHS', (str(tmp_path / 'nope'),))
    assert d2p._find_soffice() is None
    monkeypatch.setattr(d2p.shutil, 'which', lambda n: '/bin/soffice' if n == 'soffice' else '/bin/lo')
    assert d2p._find_soffice() == '/bin/soffice'


# TC5
def test_no_backend(tmp_path, monkeypatch):
    monkeypatch.setattr(d2p, '_convert_with_word', _unavail)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    with pytest.raises(d2p.BackendUnavailableError) as ei:
        d2p.convert_docx_to_pdf(_mk(tmp_path))
    assert 'Word' in str(ei.value) and 'LibreOffice' in str(ei.value)


# TC6
def _lo_setup(monkeypatch):
    monkeypatch.setattr(d2p, '_convert_with_word', _unavail)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: '/x/soffice')


def test_lo_timeout(tmp_path, monkeypatch):
    _lo_setup(monkeypatch)

    def run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(d2p.subprocess, 'run', run)
    with pytest.raises(d2p.DocxToPdfError, match='quá thời gian'):
        d2p.convert_docx_to_pdf(_mk(tmp_path), timeout=1)


def test_lo_nonzero_rc(tmp_path, monkeypatch):
    _lo_setup(monkeypatch)
    monkeypatch.setattr(d2p.subprocess, 'run',
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, b'', b'err'))
    with pytest.raises(d2p.DocxToPdfError):
        d2p.convert_docx_to_pdf(_mk(tmp_path))


def test_lo_no_output_file(tmp_path, monkeypatch):
    _lo_setup(monkeypatch)
    monkeypatch.setattr(d2p.subprocess, 'run',
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, b'', b''))
    with pytest.raises(d2p.DocxToPdfError):
        d2p.convert_docx_to_pdf(_mk(tmp_path))


# TC7
def _fake_backend(monkeypatch):
    calls = []

    def w(src, dst):
        calls.append((src, dst))
        dst.write_bytes(b'%PDF')
    monkeypatch.setattr(d2p, '_convert_with_word', w)
    return calls


def test_dst_directory(tmp_path, monkeypatch):
    _fake_backend(monkeypatch)
    d = tmp_path / 'outd'
    d.mkdir()
    out = d2p.convert_docx_to_pdf(_mk(tmp_path), d)
    assert Path(out) == d.resolve() / 'a.pdf'


def test_dst_creates_parent(tmp_path, monkeypatch):
    _fake_backend(monkeypatch)
    out = d2p.convert_docx_to_pdf(_mk(tmp_path), tmp_path / 'new' / 'sub' / 'x.pdf')
    assert Path(out).exists() and Path(out).parent.is_dir()


@pytest.mark.parametrize('name', ['A.DOCX', 'b.doc', 'c.Doc'])
def test_extensions_accepted(tmp_path, monkeypatch, name):
    _fake_backend(monkeypatch)
    assert Path(d2p.convert_docx_to_pdf(_mk(tmp_path, name))).exists()


# TC8
@pytest.mark.parametrize('name,exc', [
    ('missing.docx', FileNotFoundError), ('a.txt', ValueError),
    ('a.pdf', ValueError), ('~$abc.docx', ValueError)])
def test_rejects_input(tmp_path, monkeypatch, name, exc):
    def boom(*a, **k):
        raise AssertionError('backend called')
    monkeypatch.setattr(d2p, '_convert_with_word', boom)
    monkeypatch.setattr(d2p, '_find_soffice', boom)
    monkeypatch.setattr(d2p, '_convert_with_libreoffice', boom)
    p = tmp_path / name
    if name != 'missing.docx':
        p.write_bytes(b'x')
    with pytest.raises(exc):
        d2p.convert_docx_to_pdf(p)


# TC9
def _tree(tmp_path):
    d = tmp_path / 'in'
    (d / 'sub').mkdir(parents=True)
    for n in ('a.docx', 'b.doc', '~$a.docx', 'c.txt', 'sub/d.docx'):
        (d / n).write_bytes(b'x')
    return d


def test_collect_word_files(tmp_path):
    d = _tree(tmp_path)
    assert [p.name for p in d2p.collect_word_files(d)] == ['a.docx', 'b.doc']


def test_cli_folder(tmp_path, monkeypatch, capsys):
    _fake_backend(monkeypatch)
    d = _tree(tmp_path)
    od = tmp_path / 'outdir'
    assert d2p.main([str(d), '-o', str(od)]) == 0
    assert (od / 'a.pdf').exists() and (od / 'b.pdf').exists()
    assert 'Đã chuyển 2/2' in capsys.readouterr().out


# TC10
def test_cli_missing_input(tmp_path):
    assert d2p.main([str(tmp_path / 'nope')]) == 2


def test_cli_empty_folder(tmp_path):
    e = tmp_path / 'empty'
    e.mkdir()
    (e / 'x.txt').write_text('x')
    assert d2p.main([str(e)]) == 2


def test_cli_partial_failure(tmp_path, monkeypatch):
    def w(src, dst):
        if src.name == 'a.docx':
            raise d2p.DocxToPdfError('hỏng')
        dst.write_bytes(b'%PDF')
    monkeypatch.setattr(d2p, '_convert_with_word', w)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    d = _tree(tmp_path)
    od = tmp_path / 'o'
    assert d2p.main([str(d), '-o', str(od)]) == 1
    assert (od / 'b.pdf').exists() and not (od / 'a.pdf').exists()


def test_cli_single_file(tmp_path, monkeypatch, capsys):
    _fake_backend(monkeypatch)
    src = _mk(tmp_path)
    assert d2p.main([str(src)]) == 0
    assert capsys.readouterr().out.strip() == str((tmp_path / 'a.pdf').resolve())


def test_cli_single_file_error(tmp_path, capsys):
    p = tmp_path / 'a.txt'
    p.write_text('x')
    assert d2p.main([str(p)]) == 1
    assert 'Lỗi' in capsys.readouterr().err


# API
@pytest.fixture
def client():
    app = Flask(__name__)
    app.register_blueprint(office_bp, url_prefix='/api/office')
    return app.test_client()


def _post(client, data):
    return client.post('/api/office/docx-to-pdf', data=data,
                       content_type='multipart/form-data')


# TC11
def test_api_ok(client, monkeypatch):
    def fake(src, dst, **k):
        Path(dst).write_bytes(b'%PDF-1.4 fake')
        return str(dst)
    monkeypatch.setattr(d2p, 'convert_docx_to_pdf', fake)
    r = _post(client, {'file': (io.BytesIO(b'abc'), 'Báo cáo.docx')})
    assert r.status_code == 200
    assert r.mimetype == 'application/pdf'
    assert r.data.startswith(b'%PDF')
    cd = r.headers['Content-Disposition']
    assert 'attachment' in cd
    assert 'Báo cáo.pdf' in cd or 'B%C3%A1o%20c%C3%A1o.pdf' in cd


# TC12
@pytest.mark.parametrize('case', ['nofile', 'noname', 'txt', 'empty'])
def test_api_400(client, monkeypatch, case):
    called = []
    monkeypatch.setattr(d2p, 'convert_docx_to_pdf', lambda *a, **k: called.append(1))
    data = {
        'nofile': {'other': 'x'},
        'noname': {'file': (io.BytesIO(b'abc'), '')},
        'txt': {'file': (io.BytesIO(b'abc'), 'a.txt')},
        'empty': {'file': (io.BytesIO(b''), 'a.docx')},
    }[case]
    r = _post(client, data)
    assert r.status_code == 400
    assert 'error' in r.get_json()
    assert not called


# TC13
@pytest.mark.parametrize('exc,code', [
    (d2p.BackendUnavailableError('thiếu'), 503), (d2p.DocxToPdfError('lỗi'), 500)])
def test_api_errors(client, monkeypatch, exc, code):
    def fake(*a, **k):
        raise exc
    monkeypatch.setattr(d2p, 'convert_docx_to_pdf', fake)
    r = _post(client, {'file': (io.BytesIO(b'abc'), 'a.docx')})
    assert r.status_code == code
    assert 'error' in r.get_json()


# TC14
def test_ui_html_and_js():
    html = (ROOT / 'templates/components/workspaces/office.html').read_text(encoding='utf-8')
    js = (ROOT / 'static/js/office_converter.js').read_text(encoding='utf-8')
    assert 'id="office-pdf-input"' in html
    i = html.index('id="office-pdf-input"')
    tag = html[html.rfind('<', 0, i):html.index('>', i)]
    assert '.docx' in tag and '.doc' in tag
    assert 'id="btn-office-docx-to-pdf"' in html
    assert 'id="office-error-pdf"' in html
    assert 'id="workspace-office"' in html
    assert '/api/office/docx-to-pdf' in js
    assert "append('file'" in js
    dom = js[js.index('DOMContentLoaded'):]
    assert 'initDocxToPdfListeners' in dom


# ── Vòng 2 ───────────────────────────────────────────────────────────────────

# TC16
def test_macro_disabled_before_open(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch)
    d2p.convert_docx_to_pdf(_mk(tmp_path))
    assert st['sec_at_open'] == 3
    assert st['events'].index('sec') < st['events'].index('open')
    assert st['dispatchex'] == ['Word.Application'] and st['dispatch'] == 0


# TC17
def test_macro_fail_closed(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch, sec_raises=True)
    src = _mk(tmp_path)
    with pytest.raises(d2p.DocxToPdfError) as ei:
        d2p._convert_with_word(src.resolve(), (tmp_path / 'a.pdf').resolve())
    assert not isinstance(ei.value, d2p.BackendUnavailableError)
    assert st['open_called'] == 0
    assert st['quit'] == 1 and st['uninit'] == 1


def test_macro_fail_closed_via_convert(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch, sec_raises=True)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    with pytest.raises(d2p.DocxToPdfError, match='macro') as ei:
        d2p.convert_docx_to_pdf(_mk(tmp_path))
    assert not isinstance(ei.value, d2p.BackendUnavailableError)
    assert st['open_called'] == 0 and st['quit'] == 1


# TC18
def test_open_kwargs(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch)
    src = _mk(tmp_path)
    d2p.convert_docx_to_pdf(src)
    assert st['open_args'] == (str(src.resolve()),)
    assert st['open_kwargs'] == dict(
        ReadOnly=True, ConfirmConversions=False, AddToRecentFiles=False,
        PasswordDocument='__x__', PasswordTemplate='__x__',
        OpenAndRepair=False, NoEncodingDialog=True)
    assert st['dispatchex'] == ['Word.Application'] and st['dispatch'] == 0


# TC19
def test_stale_pdf_removed_no_output(tmp_path, monkeypatch):
    src = _mk(tmp_path)
    old = tmp_path / 'a.pdf'
    old.write_bytes(b'OLD')
    monkeypatch.setattr(d2p, '_convert_with_word', lambda s, d: None)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    with pytest.raises(d2p.DocxToPdfError):
        d2p.convert_docx_to_pdf(src)
    assert not old.exists()


def test_stale_pdf_removed_backend_unavailable(tmp_path, monkeypatch):
    src = _mk(tmp_path)
    old = tmp_path / 'a.pdf'
    old.write_bytes(b'OLD')
    monkeypatch.setattr(d2p, '_convert_with_word', _unavail)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    with pytest.raises(d2p.BackendUnavailableError):
        d2p.convert_docx_to_pdf(src)
    assert not old.exists()


# TC20
def test_stale_pdf_replaced(tmp_path, monkeypatch):
    _fake_word(monkeypatch, content=b'%PDF-new')
    src = _mk(tmp_path)
    (tmp_path / 'a.pdf').write_bytes(b'OLD')
    out = d2p.convert_docx_to_pdf(src)
    assert Path(out) == (tmp_path / 'a.pdf').resolve()
    assert Path(out).read_bytes() == b'%PDF-new'


def test_dst_absent_when_backend_called(tmp_path, monkeypatch):
    src = _mk(tmp_path)
    (tmp_path / 'a.pdf').write_bytes(b'OLD')
    seen = []

    def w(s, dst):
        seen.append(dst.exists())
        dst.write_bytes(b'%PDF')
    monkeypatch.setattr(d2p, '_convert_with_word', w)
    d2p.convert_docx_to_pdf(src)
    assert seen == [False]


def test_unlink_permission_error(tmp_path, monkeypatch):
    src = _mk(tmp_path)
    (tmp_path / 'a.pdf').write_bytes(b'OLD')
    called = []
    monkeypatch.setattr(d2p, '_convert_with_word', lambda s, d: called.append(1))
    monkeypatch.setattr(d2p, '_find_soffice', lambda: called.append(2))
    real_unlink = Path.unlink

    def bad_unlink(self, *a, **k):
        if self.name == 'a.pdf':
            raise PermissionError('locked')
        return real_unlink(self, *a, **k)
    monkeypatch.setattr(Path, 'unlink', bad_unlink)
    with pytest.raises(d2p.DocxToPdfError, match='PDF cũ'):
        d2p.convert_docx_to_pdf(src)
    assert not called


# TC21
def test_dst_equals_src_rejected(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError('backend called')
    monkeypatch.setattr(d2p, '_convert_with_word', boom)
    monkeypatch.setattr(d2p, '_find_soffice', boom)
    monkeypatch.setattr(d2p, '_convert_with_libreoffice', boom)
    src = _mk(tmp_path)
    with pytest.raises(ValueError):
        d2p.convert_docx_to_pdf(src, src)
    assert src.read_bytes() == b'fake word bytes'


# TC22
def test_dispatchex_unavailable(tmp_path, monkeypatch):
    st = _fake_word(monkeypatch, dispatchex_raises=True)
    monkeypatch.setattr(d2p, '_find_soffice', lambda: None)
    with pytest.raises(d2p.BackendUnavailableError):
        d2p.convert_docx_to_pdf(_mk(tmp_path))
    assert st['dispatchex'] == ['Word.Application'] and st['dispatch'] == 0
    assert st['open_called'] == 0


# TC23
def test_resolve_conflicts():
    names = ['a.doc', 'a.docx', 'b.doc', 'C.DOCX', 'c.doc']
    files = [Path('/x') / n for n in names]
    kept, skipped = d2p.resolve_target_conflicts(files)
    assert [p.name for p in kept] == ['a.docx', 'b.doc', 'C.DOCX']
    assert [(a.name, b.name) for a, b in skipped] == [('a.doc', 'a.docx'), ('c.doc', 'C.DOCX')]


def test_resolve_conflicts_none():
    files = [Path('/x/a.docx'), Path('/x/b.doc')]
    kept, skipped = d2p.resolve_target_conflicts(files)
    assert kept == files and skipped == []
    assert d2p.resolve_target_conflicts([]) == ([], [])


# TC24
@pytest.mark.parametrize('with_o', [True, False])
def test_cli_conflict(tmp_path, monkeypatch, capsys, with_o):
    d = tmp_path / 'in'
    d.mkdir()
    for n in ('a.docx', 'a.doc', 'b.doc'):
        (d / n).write_bytes(b'x')
    converted = []

    def w(src, dst):
        converted.append(src.name)
        dst.write_bytes(b'%PDF')
    monkeypatch.setattr(d2p, '_convert_with_word', w)
    argv = [str(d)] + (['-o', str(tmp_path / 'out')] if with_o else [])
    assert d2p.main(argv) == 0
    cap = capsys.readouterr()
    assert sorted(converted) == ['a.docx', 'b.doc']
    assert 'Cảnh báo' in cap.err and 'a.doc' in cap.err
    assert 'Đã chuyển 2/2 tệp' in cap.out
