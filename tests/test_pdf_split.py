import unittest
import io
import zipfile
from pypdf import PdfReader

from app import app
from modules.pdf.pdf_api import (
    get_pdf_page_count,
    detect_pdf_page_colors,
    parse_page_exceptions,
)

class TestPdfSplit(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.doc_path = 'docs/huong-dan-danh-gia-chat-luong-dien.pdf'

    def test_parse_page_exceptions(self):
        self.assertEqual(parse_page_exceptions(''), set())
        self.assertEqual(parse_page_exceptions('1, 2, 3'), {1, 2, 3})
        self.assertEqual(parse_page_exceptions('5; 9 10'), {5, 9, 10})
        self.assertEqual(parse_page_exceptions('1-3, 5, 8-10'), {1, 2, 3, 5, 8, 9, 10})

    def test_get_pdf_page_count(self):
        count = get_pdf_page_count(self.doc_path)
        self.assertEqual(count, 19)

    def test_detect_pdf_page_colors(self):
        colors = detect_pdf_page_colors(self.doc_path)
        self.assertIsNotNone(colors)
        self.assertEqual(len(colors), 19)
        # Trang 1: Bìa có logo Polytee -> True
        self.assertTrue(colors[1])
        # Trang 2: Mục lục trắng đen -> False
        self.assertFalse(colors[2])
        # Trang 3: Đồ thị sóng hài -> True
        self.assertTrue(colors[3])
        # Trang 4-9: Nội dung trắng đen -> False
        for p in range(4, 10):
            self.assertFalse(colors[p], f'Trang {p} phải là không màu')
        # Trang 17: Có chữ xanh đánh giá Tốt -> True
        self.assertTrue(colors[17])

    def test_split_endpoint_one_sided(self):
        with open(self.doc_path, 'rb') as f:
            pdf_bytes = f.read()

        data = {
            'file': (io.BytesIO(pdf_bytes), 'doc.pdf'),
            'two_sided': 'false',
            'separate_cover': 'true',
            'custom_filename': 'Test1Sided'
        }
        res = self.client.post('/api/pdf/split', data=data, content_type='multipart/form-data')
        self.assertEqual(res.status_code, 200)
        
        zip_buf = io.BytesIO(res.data)
        with zipfile.ZipFile(zip_buf, 'r') as z:
            names = z.namelist()
            self.assertIn('00-bia-Test1Sided.pdf', names)
            self.assertIn('01-mau-Test1Sided.pdf', names)
            self.assertIn('02-khong-mau-Test1Sided.pdf', names)
            
            cover_reader = PdfReader(io.BytesIO(z.read('00-bia-Test1Sided.pdf')))
            color_reader = PdfReader(io.BytesIO(z.read('01-mau-Test1Sided.pdf')))
            gray_reader = PdfReader(io.BytesIO(z.read('02-khong-mau-Test1Sided.pdf')))
            
            self.assertEqual(len(cover_reader.pages), 1)
            self.assertEqual(len(color_reader.pages), 9)
            self.assertEqual(len(gray_reader.pages), 9)
            self.assertEqual(len(cover_reader.pages) + len(color_reader.pages) + len(gray_reader.pages), 19)

    def test_split_endpoint_two_sided(self):
        with open(self.doc_path, 'rb') as f:
            pdf_bytes = f.read()

        data = {
            'file': (io.BytesIO(pdf_bytes), 'doc.pdf'),
            'two_sided': 'true',
            'separate_cover': 'true',
            'custom_filename': 'Test2Sided'
        }
        res = self.client.post('/api/pdf/split', data=data, content_type='multipart/form-data')
        self.assertEqual(res.status_code, 200)
        
        zip_buf = io.BytesIO(res.data)
        with zipfile.ZipFile(zip_buf, 'r') as z:
            color_reader = PdfReader(io.BytesIO(z.read('01-mau-Test2Sided.pdf')))
            gray_reader = PdfReader(io.BytesIO(z.read('02-khong-mau-Test2Sided.pdf')))
            self.assertEqual(len(color_reader.pages), 13)
            self.assertEqual(len(gray_reader.pages), 4)

if __name__ == '__main__':
    unittest.main()
