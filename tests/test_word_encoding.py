import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from modules.report.gen_word import (
    safe_extract_zip,
    build_word_report_from_zip,
    generate_table6_from_zip,
)


def _make_zip_with_byte_0xa0() -> bytes:
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w') as z:
        z.writestr('12345678901234567890X/a.png', b'fake_png_data')
        z.writestr('12345678901234567890X/PS-SD001.BMP', b'fake_bmp_data')

    data = bytearray(bio.getvalue())
    data = data.replace(b'12345678901234567890X', b'12345678901234567890\xa0')
    return bytes(data)


class TestWordZipEncoding(unittest.TestCase):
    def test_safe_extract_zip_with_0xa0_byte(self):
        zip_bytes = _make_zip_with_byte_0xa0()
        with tempfile.TemporaryDirectory() as td:
            safe_extract_zip(zip_bytes, td)
            extracted = list(Path(td).rglob('*'))
            self.assertTrue(len(extracted) >= 2)

    def test_safe_extract_zip_recovers_vietnamese_utf8(self):
        viet_name = 'Máy biến áp T1'
        viet_bytes = viet_name.encode('utf-8')

        bio = io.BytesIO()
        with zipfile.ZipFile(bio, 'w') as z:
            z.writestr('X' * len(viet_bytes) + '/a.png', b'png')
            z.writestr('12345678901234567890Y/test.txt', b'txt')

        data = bytearray(bio.getvalue())
        data = data.replace(b'X' * len(viet_bytes), viet_bytes)
        data = data.replace(b'12345678901234567890Y', b'12345678901234567890\xa0')

        with tempfile.TemporaryDirectory() as td:
            safe_extract_zip(bytes(data), td)
            extracted_names = [p.name for p in Path(td).iterdir()]
            self.assertIn(viet_name, extracted_names)

    def test_build_word_report_handles_0xa0_byte_zip(self):
        zip_bytes = _make_zip_with_byte_0xa0()
        with tempfile.TemporaryDirectory() as td:
            out_docx = Path(td) / 'output.docx'
            try:
                build_word_report_from_zip(zip_bytes, out_docx)
            except UnicodeDecodeError:
                self.fail('build_word_report_from_zip ném UnicodeDecodeError byte 0xa0!')
            except Exception as e:
                self.assertNotIsInstance(e, UnicodeDecodeError)
                self.assertNotIn('codec can\'t decode byte', str(e))


if __name__ == '__main__':
    unittest.main()
