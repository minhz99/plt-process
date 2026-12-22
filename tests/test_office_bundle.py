"""Nghiệm thu POST /api/office/bundle (TC1-TC6)."""
import io
import json
import zipfile

import pytest
from flask import Flask

from modules.office.office_api import (
    office_bp, _bundle_safe_name, _bundle_download_name)


@pytest.fixture()
def client():
    app = Flask(__name__)
    app.register_blueprint(office_bp, url_prefix='/api/office')
    return app.test_client()


def _post(client, files, **form):
    data = {'files': [(io.BytesIO(b), n) for n, b in files]}
    data.update(form)
    return client.post('/api/office/bundle', data=data,
                       content_type='multipart/form-data')


def _names(resp):
    return zipfile.ZipFile(io.BytesIO(resp.data)).namelist()


def test_tc1_happy(client):
    r = _post(client, [('a.pdf', b'%PDF-1 aaa'), ('Báo cáo.pdf', b'%PDF-1 bbb')])
    assert r.status_code == 200
    assert r.mimetype == 'application/zip'
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert sorted(z.namelist()) == sorted(['a.pdf', 'Báo cáo.pdf'])
    assert z.read('a.pdf') == b'%PDF-1 aaa'
    assert z.read('Báo cáo.pdf') == b'%PDF-1 bbb'
    assert all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist())
    assert json.loads(r.headers['X-Office-Stats'])['success'] == 2


def test_tc2_duplicate_names(client):
    r = _post(client, [('x.pdf', b'1'), ('x.pdf', b'2'), ('x.pdf', b'3')])
    assert r.status_code == 200
    assert _names(r) == ['x.pdf', 'x_1.pdf', 'x_2.pdf']


def test_tc3_traversal_via_client(client):
    r = _post(client, [('../../evil.pdf', b'1'), ('C:\\dir\\y.pdf', b'2')])
    assert r.status_code == 200
    names = _names(r)
    assert 'evil.pdf' in names and len(names) == 2
    for n in names:
        assert '/' not in n and '\\' not in n and '..' not in n


@pytest.mark.parametrize('raw,expected', [
    ('../../evil.pdf', 'evil.pdf'),
    ('C:\\dir\\y.docx', 'y.docx'),
    ('a/b\\c/báo cáo.pdf', 'báo cáo.pdf'),
    ('', 'file'), ('..', 'file'), ('.', 'file'), ('dir/..', 'file'),
])
def test_tc3_safe_name_direct(raw, expected):
    assert _bundle_safe_name(raw) == expected


def test_tc4_download_name(client):
    r = _post(client, [('a.pdf', b'1')], name='abc')
    assert 'abc.zip' in r.headers['Content-Disposition']
    r = _post(client, [('a.pdf', b'1')], name='../x.zip')
    cd = r.headers['Content-Disposition']
    assert 'x.zip' in cd and '..' not in cd
    r = _post(client, [('a.pdf', b'1')])
    assert 'office_batch.zip' in r.headers['Content-Disposition']


def test_tc4_download_name_direct():
    assert _bundle_download_name('') == 'office_batch.zip'
    assert _bundle_download_name(None) == 'office_batch.zip'
    assert _bundle_download_name('A.ZIP') == 'A.ZIP'
    assert _bundle_download_name('abc') == 'abc.zip'


def test_tc5_partial_reject(client):
    r = _post(client, [('a.pdf', b'ok'), ('b.exe', b'MZ'), ('c.pdf', b'')])
    assert r.status_code == 200
    assert _names(r) == ['a.pdf']
    stats = json.loads(r.headers['X-Office-Stats'])
    assert len(stats['skipped']) == 2
    assert stats['success'] == 1


def test_tc6_all_invalid(client):
    r = _post(client, [('b.txt', b'hello')])
    assert r.status_code == 400
    assert 'error' in r.get_json()


def test_tc6_missing_field(client):
    r = client.post('/api/office/bundle', data={'name': 'x'},
                    content_type='multipart/form-data')
    assert r.status_code == 400
    assert 'error' in r.get_json()


@pytest.mark.parametrize('bad', ['b.docx', 'b.zip', 'b.xlsx', 'b.doc', 'b.pptx', 'b'])
def test_non_pdf_skipped(client, bad):
    r = _post(client, [('a.pdf', b'ok'), (bad, b'PK-data')])
    assert r.status_code == 200
    assert _names(r) == ['a.pdf']
    stats = json.loads(r.headers['X-Office-Stats'])
    assert stats['success'] == 1 and len(stats['skipped']) == 1
    assert stats['skipped'][0].startswith(bad)


def test_all_former_office_types_rejected(client):
    r = _post(client, [('a.docx', b'PK'), ('b.zip', b'PK')])
    assert r.status_code == 400
    j = r.get_json()
    assert 'error' in j and j['stats']['success'] == 0 and len(j['stats']['skipped']) == 2


def test_uppercase_pdf_extension_accepted(client):
    r = _post(client, [('A.PDF', b'1')])
    assert r.status_code == 200 and _names(r) == ['A.PDF']
