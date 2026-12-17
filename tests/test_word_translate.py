import io
import json
import unittest
from flask import Flask
import docx

from modules.translate.translate_api import (
    translate_bp,
    _get_document_paragraphs,
    replace_paragraph_text
)


def _create_sample_docx_bytes():
    doc = docx.Document()
    h = doc.add_heading('Financial Summary', level=1)
    p1 = doc.add_paragraph('This is a test paragraph with ')
    p1.add_run('bold text').bold = True
    p1.add_run(' and normal text.')

    tbl = doc.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = 'Header 1'
    tbl.cell(0, 1).text = 'Header 2'
    tbl.cell(1, 0).text = 'Cell data 1'
    tbl.cell(1, 1).text = 'Cell data 2'

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


class TestWordTranslate(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.register_blueprint(translate_bp, url_prefix='/api/translate')
        self.client = self.app.test_client()

    def test_extract_document_paragraphs(self):
        docx_bytes = _create_sample_docx_bytes()
        doc = docx.Document(io.BytesIO(docx_bytes))
        paragraphs = _get_document_paragraphs(doc)

        self.assertGreaterEqual(len(paragraphs), 6)
        texts = [p.text for p in paragraphs]
        self.assertIn('Financial Summary', texts)
        self.assertIn('Header 1', texts)
        self.assertIn('Cell data 1', texts)

    def test_replace_paragraph_text_preserves_style(self):
        doc = docx.Document()
        p = doc.add_paragraph('Original text')
        p.runs[0].bold = True
        replace_paragraph_text(p, 'Translated text')

        self.assertEqual(p.text, 'Translated text')
        self.assertTrue(p.runs[0].bold)

    def test_api_extract(self):
        docx_bytes = _create_sample_docx_bytes()
        data = {
            'file': (io.BytesIO(docx_bytes), 'sample.docx')
        }
        resp = self.client.post('/api/translate/extract', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        json_data = resp.get_json()
        self.assertIn('segments', json_data)
        self.assertGreaterEqual(json_data['total_segments'], 6)

    def test_api_apply(self):
        docx_bytes = _create_sample_docx_bytes()
        # Thay thế câu đầu tiên
        translations = [
            {'id': 0, 'text': 'Tóm tắt tài chính'}
        ]
        data = {
            'file': (io.BytesIO(docx_bytes), 'sample.docx'),
            'translations': json.dumps(translations)
        }
        resp = self.client.post('/api/translate/apply', data=data, content_type='multipart/form-data')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')

        # Đọc lại và kiểm tra
        res_doc = docx.Document(io.BytesIO(resp.data))
        paragraphs = _get_document_paragraphs(res_doc)
        self.assertEqual(paragraphs[0].text, 'Tóm tắt tài chính')

    def test_should_translate_rules(self):
        from modules.translate.translate_api import should_translate

        # Các chuỗi chỉ chứa số, ký hiệu -> KHÔNG dịch (False)
        self.assertFalse(should_translate('12345'))
        self.assertFalse(should_translate('1,000,000'))
        self.assertFalse(should_translate('2026/09/09'))
        self.assertFalse(should_translate('10:30:00'))
        self.assertFalse(should_translate('100%'))
        self.assertFalse(should_translate('$500.50'))
        self.assertFalse(should_translate('50 km/h'))
        self.assertFalse(should_translate('100m'))
        self.assertFalse(should_translate('25°C'))
        self.assertFalse(should_translate('---'))
        self.assertFalse(should_translate('...'))
        self.assertFalse(should_translate('/'))
        self.assertFalse(should_translate('II.'))
        self.assertFalse(should_translate('A.'))

        # Các chuỗi câu văn -> CẦN dịch (True)
        self.assertTrue(should_translate('Hello world'))
        self.assertTrue(should_translate('Báo cáo tài chính'))
        self.assertTrue(should_translate('Revenue increased by 25% in 2026'))

    def test_merged_cells_and_headers_deduplicated(self):
        doc = docx.Document()
        # Header on section 1
        s1 = doc.sections[0]
        s1.header.paragraphs[0].text = 'Header Company A'

        # Section 2 with identical header text but different spacing
        s2 = doc.add_section()
        s2.header.is_linked_to_previous = False
        s2.header.paragraphs[0].text = 'Header   Company A  '

        # Body table with merged cell spanning 2 columns
        tbl = doc.add_table(rows=1, cols=2)
        cell_0 = tbl.cell(0, 0)
        cell_1 = tbl.cell(0, 1)
        cell_0.merge(cell_1)
        cell_0.paragraphs[0].text = 'Merged Header Text'

        paragraphs = _get_document_paragraphs(doc)
        texts = [p.text.strip() for p in paragraphs]

        # Header must appear only ONCE
        header_occurrences = [t for t in texts if 'Company A' in t]
        self.assertEqual(len(header_occurrences), 1)

        # Merged cell paragraph must appear only ONCE
        merged_occurrences = [t for t in texts if t == 'Merged Header Text']
        self.assertEqual(len(merged_occurrences), 1)


if __name__ == '__main__':
    unittest.main()


def test_translate_sentences_google_dung_translator(monkeypatch):
    """Hồi quy: translate_sentences_google phải tạo GoogleTranslator, không được rơi vào fallback."""
    from modules.translate import translate_api as ta

    created = []

    class FakeGoogle:
        def __init__(self, source, target):
            created.append((source, target))

        def translate(self, text):
            return '\n'.join('VI:' + x for x in text.split('\n'))

    class FailMyMemory:
        def __init__(self, *a, **k):
            raise AssertionError('không được gọi fallback MyMemory')

    monkeypatch.setattr(ta, 'DEEP_TRANSLATOR_AVAILABLE', True)
    monkeypatch.setattr(ta, 'GoogleTranslator', FakeGoogle, raising=False)
    monkeypatch.setattr(ta, 'MyMemoryTranslator', FailMyMemory, raising=False)

    out = ta.translate_sentences_google(['Hello world', 'Good morning'], 'en', 'vi')
    assert created == [('en', 'vi')]
    assert out == {'Hello world': 'VI:Hello world', 'Good morning': 'VI:Good morning'}
