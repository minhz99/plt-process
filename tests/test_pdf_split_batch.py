"""Nghiệm thu: tách file in hàng loạt (TC1..TC12)."""
import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfReader

from app import app
from modules.pdf.pdf_api import (
    _pdf_bundle_download_name,
    _pdf_bundle_folder,
    _pdf_safe_component,
)

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / 'static' / 'js' / 'pdf_splitter.js'

COLOR = b'1 0 0 rg 50 50 300 300 re f'
GRAY = b'BT /F1 24 Tf 72 700 Td (black text) Tj ET'


def make_pdf(kinds) -> bytes:
    n = len(kinds)
    objs = {1: b'<< /Type /Catalog /Pages 2 0 R >>'}
    kids = ' '.join(f'{4 + 2 * k} 0 R' for k in range(n))
    objs[2] = f'<< /Type /Pages /Kids [{kids}] /Count {n} >>'.encode()
    objs[3] = b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'
    for k, kind in enumerate(kinds):
        pg, cn = 4 + 2 * k, 5 + 2 * k
        objs[pg] = (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] '
                    f'/Resources << /Font << /F1 3 0 R >> >> /Contents {cn} 0 R >>').encode()
        c = COLOR if kind == 'c' else GRAY
        objs[cn] = f'<< /Length {len(c)} >>\nstream\n'.encode() + c + b'\nendstream'
    out = io.BytesIO()
    out.write(b'%PDF-1.4\n')
    offs = {}
    for num in sorted(objs):
        offs[num] = out.tell()
        out.write(b'%d 0 obj\n' % num + objs[num] + b'\nendobj\n')
    xpos = out.tell()
    out.write(f'xref\n0 {len(objs) + 1}\n'.encode())
    out.write(b'0000000000 65535 f \n')
    for num in sorted(objs):
        out.write(f'{offs[num]:010d} 00000 n \n'.encode())
    out.write(f'trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xpos}\n%%EOF\n'.encode())
    return out.getvalue()


@pytest.fixture
def client():
    return app.test_client()


def split(client, name, pdf, **extra):
    data = {'file': (io.BytesIO(pdf), name), 'two_sided': 'false', 'separate_cover': 'true'}
    data.update(extra)
    return client.post('/api/pdf/split', data=data, content_type='multipart/form-data')


def mkzip(entries) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for n, d in entries:
            z.writestr(n, d)
    return b.getvalue()


def bundle(client, files, **form):
    data = dict(form)
    if files is not None:
        data['files'] = [(io.BytesIO(d), n) for n, d in files]
    return client.post('/api/pdf/split-bundle', data=data, content_type='multipart/form-data')


def zip_of(res):
    return zipfile.ZipFile(io.BytesIO(res.data))


PDF4 = make_pdf('cgcg')


# ---------- TC2 ----------
def test_tc2_single_split_unchanged(client):
    res = split(client, 'doc.pdf', PDF4)
    assert res.status_code == 200
    assert 'in-doc.zip' in res.headers['Content-Disposition']
    z = zip_of(res)
    names = z.namelist()
    assert {'00-bia-doc.pdf', '01-mau-doc.pdf', '02-khong-mau-doc.pdf'} <= set(names)
    n = lambda k: len(PdfReader(io.BytesIO(z.read(k))).pages)
    assert n('00-bia-doc.pdf') == 1
    assert n('01-mau-doc.pdf') == 1
    assert n('02-khong-mau-doc.pdf') == 2


# ---------- TC3 ----------
def test_tc3_bundle_happy(client):
    ra = split(client, 'a.pdf', PDF4)
    rb = split(client, 'b.pdf', PDF4)
    assert ra.status_code == rb.status_code == 200
    res = bundle(client, [('a.zip', ra.data), ('b.zip', rb.data)])
    assert res.status_code == 200
    assert res.mimetype == 'application/zip'
    assert 'tach-file-in-hang-loat.zip' in res.headers['Content-Disposition']
    assert json.loads(res.headers['X-Pdf-Bundle-Stats'])['success'] == 2
    z = zip_of(res)
    names = set(z.namelist())
    assert names == {f'{s}/{k}-{s}.pdf' for s in 'ab'
                     for k in ('00-bia', '01-mau', '02-khong-mau')}
    assert '_LOI.txt' not in names
    za = zipfile.ZipFile(io.BytesIO(ra.data))
    assert z.read('a/00-bia-a.pdf') == za.read('00-bia-a.pdf')


# ---------- TC4 ----------
def test_tc4_errors_logged(client):
    zok = mkzip([('00-bia-a.pdf', make_pdf('c'))])
    err = '[{"name":"x.pdf","error":"File PDF phải có ít nhất 2 trang"}]'
    res = bundle(client, [('a.zip', zok)], errors=err)
    assert res.status_code == 200
    z = zip_of(res)
    assert 'a/00-bia-a.pdf' in z.namelist()
    raw = z.read('_LOI.txt')
    assert raw.startswith(b'\xef\xbb\xbf')
    txt = raw.decode('utf-8-sig')
    assert 'x.pdf' in txt and 'File PDF phải có ít nhất 2 trang' in txt


# ---------- TC5 ----------
def test_tc5_bad_files_rejected_rest_bundled(client):
    r1 = split(client, 'one.pdf', make_pdf('c'))
    assert r1.status_code == 400 and 'error' in r1.get_json()
    r2 = split(client, 'junk.pdf', b'not a pdf at all')
    assert r2.status_code in (400, 500) and 'error' in r2.get_json()
    good = [split(client, f'{s}.pdf', PDF4) for s in ('g1', 'g2')]
    res = bundle(client, [('g1.zip', good[0].data), ('g2.zip', good[1].data)],
                 errors=json.dumps([{'name': 'one.pdf', 'error': 'x'},
                                    {'name': 'junk.pdf', 'error': 'y'}]))
    assert res.status_code == 200
    names = zip_of(res).namelist()
    assert 'g1/00-bia-g1.pdf' in names and 'g2/00-bia-g2.pdf' in names


# ---------- TC6 ----------
def test_tc6_duplicate_folders(client):
    z = mkzip([('p.pdf', make_pdf('c'))])
    res = bundle(client, [('a.zip', z), ('A.zip', z), ('in-a.zip', z)])
    assert res.status_code == 200
    names = zip_of(res).namelist()
    folders = [n.split('/')[0] for n in names]
    assert len(set(f.lower() for f in folders)) == 3
    assert 'a/p.pdf' in names
    assert any(f.lower() == 'a_1' for f in folders)
    assert any(f.lower() == 'a_2' for f in folders)


def test_tc6_in_prefix_stripped(client):
    z = mkzip([('p.pdf', make_pdf('c'))])
    res = bundle(client, [('in-a.zip', z)])
    assert zip_of(res).namelist() == ['a/p.pdf']


# ---------- TC7 ----------
def test_tc7_path_safety(client):
    pdf = make_pdf('c')
    child = mkzip([('../../evil.pdf', pdf), ('/abs/x.pdf', pdf), ('dir\\y.pdf', pdf),
                   ('note.txt', b'hi'), ('sub/', b'')])
    res = bundle(client, [('../../hack.zip', child)])
    assert res.status_code == 200
    names = zip_of(res).namelist()
    assert 'note.txt' not in ' '.join(names)
    for n in names:
        assert '..' not in n and '\\' not in n and not n.startswith('/'), n
        assert n == '_LOI.txt' or re.fullmatch(r'[^/]+/[^/]+\.pdf', n), n
    assert len([n for n in names if n.endswith('.pdf')]) == 3


@pytest.mark.parametrize('raw', ['', '..', 'C:\\d\\x.zip', 'a<b>:c.zip', '  .x.  ', None])
def test_tc7_helpers(raw):
    for fn in (_pdf_safe_component, _pdf_bundle_folder, _pdf_bundle_download_name):
        out = fn(raw)
        assert out
        assert '/' not in out and '\\' not in out
        assert not any(c in out for c in '<>:"|?*')
        assert out == out.strip()
    assert _pdf_safe_component('') == 'file'
    assert _pdf_safe_component('..') == 'file'
    assert _pdf_safe_component('C:\\d\\x.zip') == 'x.zip'
    assert _pdf_safe_component('a<b>:c.zip') == 'abc.zip'
    assert _pdf_safe_component('  .x.  ') == 'x'
    assert _pdf_bundle_folder('in-a.zip') == 'a'
    assert _pdf_bundle_folder('IN-A.ZIP') == 'A'
    assert _pdf_bundle_folder('in-.zip') != ''
    assert _pdf_bundle_folder('') == 'file'
    assert _pdf_bundle_download_name('') == 'tach-file-in-hang-loat.zip'
    assert _pdf_bundle_download_name('..') == 'tach-file-in-hang-loat.zip'


# ---------- TC8 ----------
@pytest.mark.parametrize('name,expect', [('Lo-in', 'Lo-in.zip'), ('X.ZIP', 'X.ZIP'), ('../q', 'q.zip')])
def test_tc8_bundle_name(client, name, expect):
    z = mkzip([('p.pdf', make_pdf('c'))])
    res = bundle(client, [('a.zip', z)], name=name)
    assert res.status_code == 200
    cd = res.headers['Content-Disposition']
    assert f'filename={expect}' in cd or f'filename="{expect}"' in cd
    assert '..' not in cd


def test_tc8_default_name(client):
    z = mkzip([('p.pdf', make_pdf('c'))])
    res = bundle(client, [('a.zip', z)])
    assert 'tach-file-in-hang-loat.zip' in res.headers['Content-Disposition']


# ---------- TC9 ----------
def test_tc9_no_files_field(client):
    res = client.post('/api/pdf/split-bundle', data={'name': 'x'}, content_type='multipart/form-data')
    assert res.status_code == 400 and 'error' in res.get_json()


@pytest.mark.parametrize('files', [
    [('a.zip', b'hello')],
    [('a.zip', mkzip([('x.txt', b'hi')]))],
    [('a.zip', b'')],
    [('a.pdf', PDF4)],
])
def test_tc9_nothing_valid(client, files):
    res = bundle(client, files)
    assert res.status_code == 400
    j = res.get_json()
    assert 'error' in j and 'stats' in j and j['stats']['success'] == 0


def test_tc9_bad_errors_json_ignored(client):
    z = mkzip([('p.pdf', make_pdf('c'))])
    for bad in ('{oops', '{"a":1}', '"str"', '[1,2,{"x":1}]'):
        res = bundle(client, [('a.zip', z)], errors=bad)
        assert res.status_code == 200, bad
        assert '_LOI.txt' not in zip_of(res).namelist(), bad


def test_tc9_partial_skip_recorded(client):
    z = mkzip([('p.pdf', make_pdf('c'))])
    res = bundle(client, [('a.zip', z), ('bad.zip', b'hello')])
    assert res.status_code == 200
    st = json.loads(res.headers['X-Pdf-Bundle-Stats'])
    assert st['success'] == 1 and st['total'] == 2 and len(st['skipped']) == 1
    assert 'bad.zip' in zip_of(res).read('_LOI.txt').decode('utf-8-sig')


# ---------- TC10 ----------
def test_tc10_html(client):
    r = client.get('/pdf')
    assert r.status_code == 200
    h = r.get_data(as_text=True)
    m = re.search(r'<input[^>]*id="pdf-file-input"[^>]*>', h, re.S)
    assert m
    assert re.search(r'\bmultiple\b', m.group(0)) and '.pdf' in m.group(0)
    for i in ['pdf-batch-list', 'btn-pdf-download-all', 'btn-pdf-clear', 'pdf-file-input',
              'pdf-drop-area', 'btn-pdf-process', 'pdf-spinner', 'pdf-btn-text', 'pdf-file-label',
              'pdf-status', 'pdf-error', 'pdf-progress-container', 'pdf-progress-step',
              'pdf-progress-percent', 'pdf-progress-bar', 'pdf-gray-exceptions',
              'pdf-color-exceptions', 'pdf-custom-name']:
        assert f'id="{i}"' in h, i
    assert 'name="pdf-two-sided"' in h and 'name="pdf-separate-cover"' in h


def test_tc10_ids_unique_on_dashboard(client):
    h = client.get('/').get_data(as_text=True)
    ids = [i for i in re.findall(r'\bid="([^"]+)"', h) if i.startswith(('pdf-', 'btn-pdf-'))]
    assert ids
    dup = {i for i in ids if ids.count(i) > 1}
    assert not dup, dup
    assert 'pdf-batch-list' in ids


# ---------- TC11 ----------
def test_tc11_js_static():
    s = JS.read_text(encoding='utf-8')
    for k in ["'/api/pdf/split'", "'/api/pdf/split-bundle'", 'PltProgress.request',
              'PltProgress.runQueue', 'submitPdfSplit', 'submitPdfBatch', 'File ${']:
        assert k in s, k
    assert re.search(r'concurrency:\s*1', s)
    assert 'setInterval' not in s
    assert not re.search(r'^(?:const|let)\s', s, re.M)


# ---------- TC12 ----------
@pytest.mark.skipif(shutil.which('node') is None, reason='không có node')
def test_tc12_js_syntax():
    r = subprocess.run(['node', '--check', str(JS)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
