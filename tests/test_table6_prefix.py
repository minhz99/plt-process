import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from modules.report.gen_word import (
    _strip_s_prefix,
    generate_table6_docx,
    generate_table6_from_zip,
)
from modules.kew.organize_field_zip import (
    PreArrangedDevice,
    create_excel_from_prearranged,
    _strip_s_prefix as _strip_s_prefix_org,
)
import docx


class TestTable6PrefixStripping(unittest.TestCase):
    def test_strip_s_prefix_variations(self):
        cases = [
            ("S001 - Máy nén khí", "Máy nén khí"),
            ("S001-Máy nén khí", "Máy nén khí"),
            ("S0001 - MBA T1", "MBA T1"),
            ("S12 – MBA T1", "MBA T1"),
            ("S12 — MBA T1", "MBA T1"),
            ("S001_Máy bơm", "Máy bơm"),
            ("S01 - Quạt hút", "Quạt hút"),
            ("S1 - Tủ điện", "Tủ điện"),
            ("s001 - Biến tần 1", "Biến tần 1"),
            ("  S001 - Đèn chiếu sáng  ", "Đèn chiếu sáng"),
            ("Máy biến áp T1", "Máy biến áp T1"),
            ("S001", "S001"),
        ]
        for raw, expected in cases:
            self.assertEqual(_strip_s_prefix(raw), expected)
            self.assertEqual(_strip_s_prefix_org(raw), expected)

    def test_create_excel_from_prearranged_strips_prefix(self):
        import openpyxl

        with tempfile.TemporaryDirectory() as td:
            excel_path = os.path.join(td, "test_field.xlsx")
            dev1 = PreArrangedDevice(
                folder_name="S001 - Máy nén khí",
                folder_path=td,
                bmp_indices=[100, 101],
                img_start=100,
                img_end=101,
                excel_row=2,
            )
            dev2 = PreArrangedDevice(
                folder_name="S002-MBA T1",
                folder_path=td,
                bmp_indices=[102],
                img_start=102,
                img_end=102,
                excel_row=3,
            )
            create_excel_from_prearranged([dev1, dev2], excel_path)

            wb = openpyxl.load_workbook(excel_path)
            ws = wb.active
            header_map = {ws.cell(1, col).value: col for col in range(1, ws.max_column + 1)}
            name_col = header_map.get("name")
            self.assertIsNotNone(name_col)

            row2_name = ws.cell(2, name_col).value
            row3_name = ws.cell(3, name_col).value
            self.assertEqual(row2_name, "Máy nén khí")
            self.assertEqual(row3_name, "MBA T1")

    def test_generate_table6_docx_strips_prefix(self):
        devices = [
            {
                "ten": "S001 - Máy nén khí 1",
                "I": 100,
                "delta_I": 3.5,
                "cos_phi": 0.89,
                "P": 45,
                "tdd": 12.5,
            },
            {
                "ten": "S002-Bơm giải nhiệt",
                "I": 50,
                "delta_I": 2.0,
                "cos_phi": 0.95,
                "P": 22,
                "tdd": 8.0,
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "Table6.docx")
            generate_table6_docx(devices, out_docx)
            self.assertTrue(os.path.isfile(out_docx))

            doc = docx.Document(out_docx)
            all_cell_texts = [cell.text.strip() for table in doc.tables for row in table.rows for cell in row.cells]
            self.assertIn("Máy nén khí 1", all_cell_texts)
            self.assertIn("Bơm giải nhiệt", all_cell_texts)
            self.assertNotIn("S001 - Máy nén khí 1", all_cell_texts)
            self.assertNotIn("S002-Bơm giải nhiệt", all_cell_texts)

    def test_generate_table6_from_zip_mode2_no_excel(self):
        bio = io.BytesIO()
        with zipfile.ZipFile(bio, "w") as zf:
            zf.writestr("Project_Output/S001 - Máy nén khí/PS-SD100.BMP", b"fake bmp")
            zf.writestr("Project_Output/S002-MBA T1/PS-SD101.BMP", b"fake bmp")
        zip_bytes = bio.getvalue()

        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "Table6_Mode2.docx")
            _, warnings = generate_table6_from_zip(zip_bytes, out_docx)
            self.assertTrue(os.path.isfile(out_docx))

            doc = docx.Document(out_docx)
            all_cell_texts = [cell.text.strip() for table in doc.tables for row in table.rows for cell in row.cells]
            self.assertIn("Máy nén khí", all_cell_texts)
            self.assertIn("MBA T1", all_cell_texts)
            self.assertNotIn("S001 - Máy nén khí", all_cell_texts)
            self.assertNotIn("S002-MBA T1", all_cell_texts)


if __name__ == "__main__":
    unittest.main()
