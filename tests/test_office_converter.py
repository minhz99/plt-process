import functools
import io
import json
import platform
import zipfile
import unittest
from flask import Flask

from modules.office.office_api import (
    office_bp,
    inspect_zip_entries,
    repack_to_clean_office_zip,
    extract_media_from_zip
)


@functools.lru_cache(maxsize=None)
def _word_com_available():
    """True chỉ khi có Windows + pywin32 + Microsoft Word (COM Word.Application)."""
    if platform.system() != "Windows":
        return False
    try:
        import pythoncom
        import win32com.client
    except Exception:
        return False
    inited = False
    try:
        pythoncom.CoInitialize()
        inited = True
        app = win32com.client.Dispatch("Word.Application")
        try:
            app.Quit()
        except Exception:
            pass
        return True
    except Exception:
        return False
    finally:
        if inited:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _create_mock_docx_bytes(include_media=True):
    """Tạo tệp .docx giả lập với cấu trúc OpenXML chuẩn."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
        z.writestr('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Polytee Process Test</w:t></w:r></w:p></w:body></w:document>')
        if include_media:
            z.writestr('word/media/image1.png', b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRmock_png_data')
            z.writestr('word/media/image2.jpg', b'\xff\xd8\xff\xe0\x00\x10JFIFmock_jpeg_data')
    buffer.seek(0)
    return buffer.getvalue()


def _create_mock_xlsx_bytes():
    """Tạo tệp .xlsx giả lập với cấu trúc OpenXML chuẩn."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
        z.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>')
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet/>')
    buffer.seek(0)
    return buffer.getvalue()


def _create_mock_pptx_bytes():
    """Tạo tệp .pptx giả lập với cấu trúc OpenXML chuẩn."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
        z.writestr('ppt/presentation.xml', '<presentation/>')
    buffer.seek(0)
    return buffer.getvalue()


def _create_nested_mock_zip_bytes():
    """Tạo tệp zip bị lỗi lồng thư mục do nén Windows (MyDoc/word/...)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('MyFolder/[Content_Types].xml', '<Types/>')
        z.writestr('MyFolder/_rels/.rels', '<Relationships/>')
        z.writestr('MyFolder/word/document.xml', '<document/>')
        z.writestr('MyFolder/__MACOSX/._document.xml', b'junk')
    buffer.seek(0)
    return buffer.getvalue()


class TestOfficeConverter(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.register_blueprint(office_bp, url_prefix='/api/office')
        self.client = self.app.test_client()

    def test_inspect_docx(self):
        docx_bytes = _create_mock_docx_bytes(include_media=True)
        info = inspect_zip_entries(docx_bytes)
        self.assertTrue(info['is_valid_zip'])
        self.assertTrue(info['is_openxml'])
        self.assertEqual(info['detected_type'], 'word')
        self.assertEqual(info['suggested_ext'], '.docx')
        self.assertEqual(info['media_count'], 2)
        self.assertFalse(info['is_nested'])

    def test_inspect_xlsx_and_pptx(self):
        xlsx_bytes = _create_mock_xlsx_bytes()
        info_xlsx = inspect_zip_entries(xlsx_bytes)
        self.assertEqual(info_xlsx['detected_type'], 'excel')
        self.assertEqual(info_xlsx['suggested_ext'], '.xlsx')

        pptx_bytes = _create_mock_pptx_bytes()
        info_pptx = inspect_zip_entries(pptx_bytes)
        self.assertEqual(info_pptx['detected_type'], 'powerpoint')
        self.assertEqual(info_pptx['suggested_ext'], '.pptx')

    def test_inspect_nested_zip(self):
        nested_bytes = _create_nested_mock_zip_bytes()
        info = inspect_zip_entries(nested_bytes)
        self.assertTrue(info['is_nested'])
        self.assertEqual(info['nested_prefix'], 'MyFolder/')
        self.assertEqual(info['detected_type'], 'word')

    def test_repack_flatten_nested(self):
        nested_bytes = _create_nested_mock_zip_bytes()
        clean_bytes, info = repack_to_clean_office_zip(nested_bytes, auto_flatten=True)
        with zipfile.ZipFile(io.BytesIO(clean_bytes), 'r') as z:
            names = z.namelist()
            self.assertIn('[Content_Types].xml', names)
            self.assertIn('word/document.xml', names)
            # Ensure junk is stripped
            self.assertNotIn('MyFolder/__MACOSX/._document.xml', names)

    def test_extract_media(self):
        docx_bytes = _create_mock_docx_bytes(include_media=True)
        media_zip, count = extract_media_from_zip(docx_bytes)
        self.assertEqual(count, 2)
        with zipfile.ZipFile(io.BytesIO(media_zip), 'r') as z:
            names = z.namelist()
            self.assertIn('image1.png', names)
            self.assertIn('image2.jpg', names)

    def test_api_to_zip_single(self):
        docx_bytes = _create_mock_docx_bytes()
        data = {
            'files': (io.BytesIO(docx_bytes), 'document.docx')
        }
        resp = self.client.post('/api/office/to-zip', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, 'application/zip')
        stats = json.loads(resp.headers.get('X-Office-Stats'))
        self.assertEqual(stats['success'], 1)

    def test_api_to_zip_extract_media(self):
        docx_bytes = _create_mock_docx_bytes(include_media=True)
        data = {
            'files': (io.BytesIO(docx_bytes), 'document.docx'),
            'extract_media_only': 'true'
        }
        resp = self.client.post('/api/office/to-zip', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        stats = json.loads(resp.headers.get('X-Office-Stats'))
        self.assertEqual(stats['media_count'], 2)

    def test_api_to_office_auto_detect(self):
        # Nén một file zip Word và kiểm tra API chuyển ngược lại thành docx
        docx_bytes = _create_mock_docx_bytes()
        data = {
            'files': (io.BytesIO(docx_bytes), 'report.zip'),
            'target_format': 'auto'
        }
        resp = self.client.post('/api/office/to-office', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        stats = json.loads(resp.headers.get('X-Office-Stats'))
        self.assertEqual(stats['success'], 1)
        self.assertEqual(stats['items'][0]['converted'], 'report.docx')

    def test_api_to_office_flatten(self):
        nested_bytes = _create_nested_mock_zip_bytes()
        data = {
            'files': (io.BytesIO(nested_bytes), 'nested_report.zip'),
            'target_format': 'docx',
            'auto_flatten': 'true'
        }
        resp = self.client.post('/api/office/to-office', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        stats = json.loads(resp.headers.get('X-Office-Stats'))
        self.assertTrue(stats['items'][0]['flattened'])

    @unittest.skipUnless(_word_com_available(), "Cần Windows + Microsoft Word (pywin32, COM Word.Application) để chuyển định dạng Office cũ .doc")
    def test_api_to_office_legacy_doc(self):
        # Chuyển từ ZIP sang định dạng cũ .doc
        import docx
        d = docx.Document()
        d.add_paragraph("Valid docx content for legacy conversion")
        buf = io.BytesIO()
        d.save(buf)
        buf.seek(0)
        real_docx_bytes = buf.getvalue()

        data = {
            'files': (io.BytesIO(real_docx_bytes), 'report.zip'),
            'target_format': 'doc'
        }
        resp = self.client.post('/api/office/to-office', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, 'application/msword')
        stats = json.loads(resp.headers.get('X-Office-Stats'))
        self.assertEqual(stats['success'], 1)
        self.assertEqual(stats['items'][0]['converted'], 'report.doc')
        # Kiểm tra OLE magic header của file .doc
        self.assertTrue(resp.data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'))

    @unittest.skipUnless(_word_com_available(), "Cần Windows + Microsoft Word (pywin32, COM Word.Application) để chuyển định dạng Office cũ .doc")
    def test_api_to_zip_legacy_doc(self):
        import docx
        from modules.office.office_api import convert_modern_to_legacy_bytes
        d = docx.Document()
        d.add_paragraph("Legacy document test")
        buf = io.BytesIO()
        d.save(buf)
        buf.seek(0)
        doc_bytes = convert_modern_to_legacy_bytes(buf.getvalue(), '.doc')

        data = {
            'files': (io.BytesIO(doc_bytes), 'old_document.doc')
        }
        resp = self.client.post('/api/office/to-zip', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, 'application/zip')
        stats = json.loads(resp.headers.get('X-Office-Stats'))
        self.assertEqual(stats['success'], 1)


if __name__ == '__main__':
    unittest.main()
