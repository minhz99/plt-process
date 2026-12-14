"""Test PDF -> Scan (TC1..TC17)."""
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from flask import Flask

pypdf = pytest.importorskip('pypdf')
pdfplumber = pytest.importorskip('pdfplumber')
pytest.importorskip('pypdfium2')

from pypdf import PdfReader, PdfWriter  # noqa: E402
from pypdf.annotations import Link  # noqa: E402

from modules.office import pdf_to_scan as p2s  # noqa: E402
from modules.office.office_api import office_bp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


# ---------- helpers ----------
def make_pdf(sizes=((595, 842),), rotate=None, text='SECRET 12345') -> bytes:
    """Tạo PDF có chữ bằng bytes thô. rotate: dict {chỉ số trang: góc}."""
    rotate = rotate or {}
    n = len(sizes)
    objs = {}
    objs[1] = b'<< /Type /Catalog /Pages 2 0 R >>'
    kids = ' '.join(f'{4 + 2 * k} 0 R' for k in range(n))
    objs[2] = f'<< /Type /Pages /Kids [{kids}] /Count {n} >>'.encode()
    objs[3] = b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'
    for k, (w, h) in enumerate(sizes):
        pg, cn = 4 + 2 * k, 5 + 2 * k
        rot = f' /Rotate {rotate[k]}' if k in rotate else ''
        objs[pg] = (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}]{rot} '
                    f'/Resources << /Font << /F1 3 0 R >> >> /Contents {cn} 0 R >>').encode()
        c = f'BT /F1 24 Tf 72 {min(700, h - 50)} Td ({text}) Tj ET'.encode()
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


def rich_pdf() -> bytes:
    """PDF có metadata, link, outline."""
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf())))
    w.add_metadata({'/Title': 'Bí mật', '/Author': 'X'})
    w.add_annotation(0, Link(rect=(50, 50, 200, 100), url='https://example.com'))
    w.add_outline_item('Chương 1', 0)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def locked_pdf() -> bytes:
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(make_pdf())))
    w.encrypt('pw', algorithm='RC4-128')
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def texts(data: bytes):
    r = PdfReader(io.BytesIO(data))
    a = ''.join((p.extract_text() or '') for p in r.pages).strip()
    with pdfplumber.open(io.BytesIO(data)) as d:
        b = ''.join((p.extract_text() or '') for p in d.pages).strip()
    return a, b


def images(page):
    xo = page['/Resources']['/XObject']
    return [xo[k].get_object() for k in xo if xo[k].get_object().get('/Subtype') == '/Image']


@pytest.fixture(scope='module')
def a4():
    return make_pdf()


@pytest.fixture
def src_file(tmp_path):
    p = tmp_path / 'doc.pdf'
    p.write_bytes(make_pdf())
    return p


def test_sample_has_text():
    assert 'SECRET' in PdfReader(io.BytesIO(make_pdf())).pages[0].extract_text()


# ---------- TC1 ----------
def test_tc1_no_text_layer(a4):
    out = p2s.scan_pdf_bytes(a4)
    assert out.startswith(b'%PDF')
    assert texts(out) == ('', '')


# ---------- TC2 ----------
@pytest.mark.parametrize('sizes', [((595, 842),), ((595, 842), (842, 595), (300, 400))])
def test_tc2_page_count(sizes):
    out = p2s.scan_pdf_bytes(make_pdf(sizes))
    assert len(PdfReader(io.BytesIO(out)).pages) == len(sizes)


# ---------- TC3 ----------
def test_tc3_page_sizes():
    sizes = ((595, 842), (842, 595), (300, 400))
    r = PdfReader(io.BytesIO(p2s.scan_pdf_bytes(make_pdf(sizes))))
    for pg, (w, h) in zip(r.pages, sizes):
        mb = pg.mediabox
        assert abs(float(mb.width) - w) <= 1 and abs(float(mb.height) - h) <= 1


def test_tc3_rotate():
    out = p2s.scan_pdf_bytes(make_pdf(((595, 842),), rotate={0: 90}))
    pg = PdfReader(io.BytesIO(out)).pages[0]
    assert abs(float(pg.mediabox.width) - 842) <= 1
    assert abs(float(pg.mediabox.height) - 595) <= 1
    assert int(pg.get('/Rotate', 0) or 0) == 0


# ---------- TC4 ----------
def test_tc4_metadata_and_interactive_removed():
    src = rich_pdf()
    sr = PdfReader(io.BytesIO(src))
    assert sr.metadata and '/Title' in sr.metadata  # nguồn có thật
    assert '/Annots' in sr.pages[0] and '/Outlines' in sr.trailer['/Root']
    out = p2s.scan_pdf_bytes(src)
    r = PdfReader(io.BytesIO(out))
    md = r.metadata
    assert md is None or ('/Title' not in md and '/Author' not in md)
    assert '/Info' not in r.trailer
    root = r.trailer['/Root']
    for k in ('/AcroForm', '/Outlines', '/Metadata', '/Names', '/OpenAction'):
        assert k not in root
    for pg in r.pages:
        assert '/Annots' not in pg
        assert '/Font' not in pg['/Resources']
    assert 'Bí mật'.encode() not in out and b'example.com' not in out


# ---------- TC5 ----------
@pytest.mark.parametrize('kw,cs,flt', [
    ({}, '/DeviceRGB', '/DCTDecode'),
    ({'gray': True}, '/DeviceGray', '/DCTDecode'),
    ({'png': True}, '/DeviceRGB', '/FlateDecode'),
    ({'png': True, 'gray': True}, '/DeviceGray', '/FlateDecode'),
])
def test_tc5_image_filters(kw, cs, flt):
    out = p2s.scan_pdf_bytes(make_pdf(((595, 842), (842, 595))), dpi=72, **kw)
    for pg in PdfReader(io.BytesIO(out)).pages:
        ims = images(pg)
        assert len(ims) == 1
        assert ims[0]['/Filter'] == flt and ims[0]['/ColorSpace'] == cs
        assert ims[0]['/BitsPerComponent'] == 8


# ---------- TC6 ----------
@pytest.mark.parametrize('dpi', [72, 150])
def test_tc6_resolution(a4, dpi):
    out = p2s.scan_pdf_bytes(a4, dpi=dpi)
    im = images(PdfReader(io.BytesIO(out)).pages[0])[0]
    assert abs(int(im['/Width']) - 595 * dpi / 72) <= 2


# ---------- TC7 ----------
def test_tc7_quality_affects_size(a4):
    lo = p2s.scan_pdf_bytes(a4, quality=20)
    hi = p2s.scan_pdf_bytes(a4, quality=95)
    assert len(lo) < len(hi)


# ---------- TC8 ----------
@pytest.mark.parametrize('dpi,q', [(72, 1), (300, 95), (72, 95), (300, 1)])
def test_tc8_validate_ok(dpi, q):
    assert p2s.validate_options(dpi, q) is None


@pytest.mark.parametrize('dpi,q', [
    (71, 80), (301, 80), (150, 0), (150, 96), (150.0, 80), (True, 80), (150, 80.0), (150, True), ('150', 80),
])
def test_tc8_validate_bad(dpi, q):
    with pytest.raises(ValueError):
        p2s.validate_options(dpi, q)


def test_tc8_scan_bytes_rejects_bad_options(a4):
    with pytest.raises(ValueError):
        p2s.scan_pdf_bytes(a4, dpi=71)
    with pytest.raises(ValueError):
        p2s.scan_pdf_bytes(a4, quality=96)


def test_tc8_huge_page_capped(monkeypatch):
    monkeypatch.setattr(p2s, 'MAX_PAGE_PIXELS', 1_000_000)
    out = p2s.scan_pdf_bytes(make_pdf(((5000, 5000),)), dpi=300)
    pg = PdfReader(io.BytesIO(out)).pages[0]
    im = images(pg)[0]
    assert int(im['/Width']) * int(im['/Height']) <= 1_000_000
    assert abs(float(pg.mediabox.width) - 5000) <= 1 and abs(float(pg.mediabox.height) - 5000) <= 1


def test_tc8_cap_only_affects_big_page(monkeypatch):
    monkeypatch.setattr(p2s, 'MAX_PAGE_PIXELS', 1_000_000)
    out = p2s.scan_pdf_bytes(make_pdf(((200, 200), (5000, 5000))), dpi=72)
    r = PdfReader(io.BytesIO(out))
    small = images(r.pages[0])[0]
    assert abs(int(small['/Width']) - 200) <= 2


def test_tc8_real_cap_default():
    # 5000x5000pt @300dpi = 434M px > 40M: phải bị hạ độ phân giải
    out = p2s.scan_pdf_bytes(make_pdf(((5000, 5000),)), dpi=300, gray=True)
    im = images(PdfReader(io.BytesIO(out)).pages[0])[0]
    assert int(im['/Width']) * int(im['/Height']) <= p2s.MAX_PAGE_PIXELS


def test_r3_fit_scale_5000_at_300():
    import math
    s = p2s._fit_scale(5000, 5000, 300)
    n = math.ceil(5000 * s)
    assert n * n <= 40_000_000
    assert n >= 6320


def test_r3_fit_scale_normal_page_unchanged():
    assert p2s._fit_scale(595, 842, 150) == 150 / 72
    assert p2s._fit_scale(595, 842, 72) == 1.0


@pytest.mark.parametrize('w,h', [(4999.7, 3001.3), (14400, 14400), (3, 20000), (5000, 5000), (595, 842)])
@pytest.mark.parametrize('cap', [40_000_000, 1_000_000])
@pytest.mark.parametrize('dpi', [72, 300])
def test_r3_fit_scale_ceil_within_cap(w, h, cap, dpi):
    import math
    s = p2s._fit_scale(w, h, dpi, cap)
    assert s > 0
    assert math.ceil(w * s) * math.ceil(h * s) <= cap


def test_r3_fit_scale_reads_module_cap_at_call_time(monkeypatch):
    import math
    monkeypatch.setattr(p2s, 'MAX_PAGE_PIXELS', 1_000_000)
    s = p2s._fit_scale(5000, 5000, 300)
    assert math.ceil(5000 * s) ** 2 <= 1_000_000


def test_r4_mediabox_5000_default_cap():
    out = p2s.scan_pdf_bytes(make_pdf(((5000, 5000),)), dpi=300, gray=True)
    pg = PdfReader(io.BytesIO(out)).pages[0]
    assert abs(float(pg.mediabox.width) - 5000) <= 1 and abs(float(pg.mediabox.height) - 5000) <= 1


# ---------- TC9 ----------
def test_tc9_password():
    locked = locked_pdf()
    with pytest.raises(p2s.PdfPasswordError) as ei:
        p2s.scan_pdf_bytes(locked)
    assert 'mật khẩu' in str(ei.value)


@pytest.mark.parametrize('data', [b'%PDF-1.4\n garbage', b'not a pdf', b''])
def test_tc9_invalid(data):
    with pytest.raises(p2s.PdfInvalidError) as ei:
        p2s.scan_pdf_bytes(data)
    assert not isinstance(ei.value, p2s.PdfPasswordError)


def test_tc9_hierarchy():
    assert issubclass(p2s.PdfPasswordError, p2s.PdfToScanError)
    assert issubclass(p2s.PdfInvalidError, p2s.PdfToScanError)


# ---------- TC10 ----------
def test_tc10_default_dst(src_file):
    r = p2s.scan_pdf_file(src_file)
    assert Path(r) == src_file.parent / 'doc_scan.pdf'
    assert Path(r).is_absolute() and Path(r).read_bytes().startswith(b'%PDF')


def test_tc10_dst_dir(src_file, tmp_path):
    d = tmp_path / 'outd'
    d.mkdir()
    r = p2s.scan_pdf_file(src_file, d)
    assert Path(r) == d.resolve() / 'doc_scan.pdf'


def test_tc10_dst_creates_parent(src_file, tmp_path):
    dst = tmp_path / 'a' / 'b' / 'x.pdf'
    r = p2s.scan_pdf_file(src_file, dst)
    assert Path(r) == dst.resolve() and dst.is_file()


def test_tc10_dst_same_as_src(src_file):
    before = src_file.read_bytes()
    with pytest.raises(ValueError):
        p2s.scan_pdf_file(src_file, src_file)
    assert src_file.read_bytes() == before


def test_tc10_bad_extension(tmp_path):
    p = tmp_path / 'a.txt'
    p.write_text('x')
    with pytest.raises(ValueError):
        p2s.scan_pdf_file(p)


def test_tc10_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        p2s.scan_pdf_file(tmp_path / 'nope.pdf')


def test_tc10_uppercase_ext(tmp_path):
    p = tmp_path / 'A.PDF'
    p.write_bytes(make_pdf())
    assert Path(p2s.scan_pdf_file(p)).name == 'A_scan.pdf'


def test_tc10_broken_leaves_nothing(tmp_path):
    p = tmp_path / 'bad.pdf'
    p.write_bytes(b'%PDF-1.4\n garbage')
    with pytest.raises(p2s.PdfToScanError):
        p2s.scan_pdf_file(p)
    assert sorted(x.name for x in tmp_path.iterdir()) == ['bad.pdf']
    with pytest.raises(p2s.PdfToScanError):
        p2s.scan_pdf_file(p, tmp_path / 'sub' / 'o.pdf')
    assert sorted(x.name for x in tmp_path.iterdir()) == ['bad.pdf']


def test_tc10_broken_keeps_old_dst(tmp_path):
    p = tmp_path / 'bad.pdf'
    p.write_bytes(b'%PDF-1.4\n garbage')
    old = tmp_path / 'bad_scan.pdf'
    old.write_bytes(b'OLD')
    with pytest.raises(p2s.PdfToScanError):
        p2s.scan_pdf_file(p)
    assert old.read_bytes() == b'OLD'


# ---------- TC11 ----------
def test_tc11_cli_single(src_file, capsys):
    assert p2s.main([str(src_file)]) == 0
    out = capsys.readouterr().out.strip()
    assert Path(out) == src_file.parent / 'doc_scan.pdf' and Path(out).is_file()


def test_tc11_cli_options(src_file, tmp_path, capsys):
    o = tmp_path / 'o' / 'r.pdf'
    assert p2s.main([str(src_file), '-o', str(o), '--dpi', '100', '--quality', '60', '--gray']) == 0
    im = images(PdfReader(str(o)).pages[0])[0]
    assert im['/ColorSpace'] == '/DeviceGray'


def test_tc11_cli_png(src_file):
    assert p2s.main([str(src_file), '--png']) == 0
    im = images(PdfReader(str(src_file.parent / 'doc_scan.pdf')).pages[0])[0]
    assert im['/Filter'] == '/FlateDecode'


@pytest.mark.parametrize('extra', [['--dpi', '50'], ['--dpi', '301'], ['--quality', '0'], ['--quality', '96']])
def test_tc11_cli_bad_options(src_file, extra, capsys):
    assert p2s.main([str(src_file)] + extra) == 2
    assert 'Lỗi' in capsys.readouterr().err
    assert not (src_file.parent / 'doc_scan.pdf').exists()


def test_tc11_cli_missing(tmp_path, capsys):
    assert p2s.main([str(tmp_path / 'nope.pdf')]) == 2
    assert 'Lỗi' in capsys.readouterr().err


def test_tc11_cli_broken(tmp_path, capsys):
    p = tmp_path / 'bad.pdf'
    p.write_bytes(b'%PDF-1.4\n garbage')
    assert p2s.main([str(p)]) == 1
    assert 'Lỗi' in capsys.readouterr().err


def test_tc11_cli_subprocess(src_file, tmp_path):
    o = tmp_path / 'sp.pdf'
    r = subprocess.run([sys.executable, '-m', 'modules.office.pdf_to_scan', str(src_file), '-o', str(o)],
                       cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stderr
    assert len(PdfReader(str(o)).pages) == 1
    assert texts(o.read_bytes()) == ('', '')


# ---------- TC12 ----------
def _folder(tmp_path):
    d = tmp_path / 'in'
    (d / 'sub').mkdir(parents=True)
    good = make_pdf()
    (d / 'a.pdf').write_bytes(good)
    (d / 'b.PDF').write_bytes(good)
    (d / 'c.txt').write_text('x')
    (d / 'a_scan.pdf').write_bytes(good)
    (d / 'sub' / 'd.pdf').write_bytes(good)
    return d


def test_tc12_folder(tmp_path, capsys):
    d = _folder(tmp_path)
    o = tmp_path / 'outdir'
    assert p2s.main([str(d), '-o', str(o)]) == 0
    cap = capsys.readouterr()
    assert sorted(x.name for x in o.iterdir()) == ['a_scan.pdf', 'b_scan.pdf']
    assert 'Đã chuyển 2/2 tệp' in cap.out
    assert 'a_scan.pdf' in cap.err and 'Cảnh báo' in cap.err
    assert not (d / 'sub' / 'd_scan.pdf').exists()
    assert not (d / 'a_scan_scan.pdf').exists()


def test_tc12_folder_no_output_dir(tmp_path, capsys):
    d = _folder(tmp_path)
    assert p2s.main([str(d)]) == 0
    assert (d / 'b_scan.pdf').is_file()
    assert not (d / 'a_scan_scan.pdf').exists()


def test_tc12_folder_partial_fail(tmp_path, capsys):
    d = tmp_path / 'in'
    d.mkdir()
    (d / 'good.pdf').write_bytes(make_pdf())
    (d / 'bad.pdf').write_bytes(b'%PDF-1.4\n garbage')
    o = tmp_path / 'o'
    assert p2s.main([str(d), '-o', str(o)]) == 1
    cap = capsys.readouterr()
    assert (o / 'good_scan.pdf').is_file() and not (o / 'bad_scan.pdf').exists()
    assert 'Lỗi (bad.pdf)' in cap.err and 'Đã chuyển 1/2 tệp' in cap.out


def test_tc12_folder_empty(tmp_path, capsys):
    d = tmp_path / 'e'
    d.mkdir()
    (d / 'x.txt').write_text('x')
    assert p2s.main([str(d)]) == 2
    assert 'Không có tệp PDF' in capsys.readouterr().err


def test_tc12_folder_only_scan_files(tmp_path, capsys):
    d = tmp_path / 'e'
    d.mkdir()
    (d / 'x_scan.pdf').write_bytes(make_pdf())
    assert p2s.main([str(d)]) == 2


# ---------- endpoint ----------
@pytest.fixture
def client():
    app = Flask(__name__)
    app.register_blueprint(office_bp, url_prefix='/api/office')
    return app.test_client()


def post(client, data):
    return client.post('/api/office/pdf-to-scan', data=data, content_type='multipart/form-data')


def f(data, name):
    return (io.BytesIO(data), name)


# TC13
def test_tc13_single(client, a4):
    r = post(client, {'files': f(a4, 'Báo cáo.pdf')})
    assert r.status_code == 200 and r.mimetype == 'application/pdf'
    assert r.data.startswith(b'%PDF')
    cd = r.headers['Content-Disposition']
    from urllib.parse import quote
    assert 'Báo cáo_scan.pdf' in cd or quote('Báo cáo_scan.pdf') in cd
    assert texts(r.data) == ('', '')


def test_tc13_params_applied(client, a4):
    r = post(client, {'files': f(a4, 'a.pdf'), 'dpi': '100', 'quality': '50', 'gray': 'true'})
    assert r.status_code == 200
    im = images(PdfReader(io.BytesIO(r.data)).pages[0])[0]
    assert im['/ColorSpace'] == '/DeviceGray'
    assert abs(int(im['/Width']) - 595 * 100 / 72) <= 2


def test_tc13_png_param(client, a4):
    r = post(client, {'files': f(a4, 'a.pdf'), 'png': 'on'})
    im = images(PdfReader(io.BytesIO(r.data)).pages[0])[0]
    assert im['/Filter'] == '/FlateDecode'


def test_tc13_singular_field(client, a4):
    r = post(client, {'file': f(a4, 'a.pdf')})
    assert r.status_code == 200 and r.data.startswith(b'%PDF')


# TC14
def test_tc14_multi_zip(client, a4):
    r = post(client, {'files': [f(a4, 'a.pdf'), f(a4, 'a.pdf')]})
    assert r.status_code == 200 and r.mimetype == 'application/zip'
    zf = zipfile.ZipFile(io.BytesIO(r.data))
    names = zf.namelist()
    assert len(names) == 2 and len(set(names)) == 2 and all(n.endswith('.pdf') for n in names)
    for n in names:
        assert len(PdfReader(io.BytesIO(zf.read(n))).pages) == 1
    st = json.loads(r.headers['X-Office-Stats'])
    assert st['success'] == 2 and st['failed'] == 0
    assert 'X-Office-Stats' in r.headers['Access-Control-Expose-Headers']


def test_tc14_one_good_one_bad(client, a4):
    r = post(client, {'files': [f(a4, 'a.pdf'), f(b'not a pdf', 'b.pdf')]})
    assert r.status_code == 200 and r.mimetype == 'application/zip'
    assert len(zipfile.ZipFile(io.BytesIO(r.data)).namelist()) == 1
    st = json.loads(r.headers['X-Office-Stats'])
    assert st['failed'] == 1 and st['success'] == 1 and len(st['errors']) == 1


def test_tc14_all_bad(client):
    r = post(client, {'files': [f(b'not a pdf', 'a.pdf'), f(b'%PDF-1.4\n garbage', 'b.pdf')]})
    assert r.status_code == 400
    j = r.get_json()
    assert 'error' in j and j['stats']['failed'] == 2


# TC15
def test_tc15_no_file(client):
    r = post(client, {'dpi': '150'})
    assert r.status_code == 400 and 'error' in r.get_json()


def test_tc15_empty_name(client, a4):
    r = post(client, {'files': f(a4, '')})
    assert r.status_code == 400 and 'error' in r.get_json()


@pytest.mark.parametrize('name,data', [('a.txt', b'hello'), ('a.pdf', b'')])
def test_tc15_bad_file(client, name, data):
    r = post(client, {'files': f(data, name)})
    assert r.status_code == 400 and 'error' in r.get_json()


@pytest.mark.parametrize('extra', [
    {'dpi': '500'}, {'dpi': 'abc'}, {'dpi': '71'}, {'dpi': '301'}, {'quality': '0'}, {'quality': '96'},
    {'quality': 'x'}, {'dpi': '72.5'},
])
def test_tc15_bad_params_not_processed(client, a4, monkeypatch, extra):
    called = []
    monkeypatch.setattr(p2s, 'scan_pdf_bytes', lambda *a, **k: called.append(1) or b'')
    r = post(client, dict({'files': f(a4, 'a.pdf')}, **extra))
    assert r.status_code == 400 and 'error' in r.get_json()
    assert not called


@pytest.mark.parametrize('extra', [{'dpi': '72'}, {'dpi': '300'}, {'quality': '1'}, {'quality': '95'}])
def test_tc15_boundary_params_ok(client, a4, extra):
    r = post(client, dict({'files': f(a4, 'a.pdf')}, **extra))
    assert r.status_code == 200


def test_tc15_password(client):
    r = post(client, {'files': f(locked_pdf(), 'k.pdf')})
    assert r.status_code == 400 and 'mật khẩu' in r.get_json()['error']


def test_tc15_corrupt(client):
    r = post(client, {'files': f(b'%PDF-1.4\n garbage', 'k.pdf')})
    assert r.status_code == 400 and 'hỏng' in r.get_json()['error']


def test_tc15_server_error_is_500(client, a4, monkeypatch):
    def boom(*a, **k):
        raise p2s.PdfToScanError('Lỗi render trang 1: x')
    monkeypatch.setattr(p2s, 'scan_pdf_bytes', boom)
    r = post(client, {'files': f(a4, 'a.pdf')})
    assert r.status_code == 500 and 'render' in r.get_json()['error']


# ---------- TC16 ----------
def test_tc16_html():
    h = (ROOT / 'templates/components/workspaces/office.html').read_text(encoding='utf-8')
    for s in ('id="office-scan-card"', 'id="btn-office-pdf-to-scan"', 'id="office-error-scan"',
              'id="office-scan-dpi"', 'id="office-scan-quality"', 'id="office-scan-gray"',
              'id="office-scan-png"', 'PDF ➔ Scan'):
        assert s in h, s
    tag = re.search(r'<input[^>]*id="office-scan-input"[^>]*>', h)
    assert tag and 'accept=".pdf"' in tag.group(0) and 'multiple' in tag.group(0)


def test_tc16_js():
    j = (ROOT / 'static/js/office_converter.js').read_text(encoding='utf-8')
    assert '/api/office/pdf-to-scan' in j and "append('files'" in j
    assert 'initPdfToScanListeners' in j.split('DOMContentLoaded', 1)[1]


# ---------- TC17 ----------
@pytest.mark.parametrize('fn', ['requirements.txt', 'requirements-dev.txt'])
def test_tc17_requirements(fn):
    lines = (ROOT / fn).read_text(encoding='utf-8').splitlines()
    assert any(l.startswith('pypdfium2') for l in lines)
