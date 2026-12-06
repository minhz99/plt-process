import unittest
from modules.kew.organize_field_zip import file_code_to_s_name, _to_int_img

class TestFileCodeAndImgParsing(unittest.TestCase):
    def test_file_code_to_s_name(self):
        # Số nguyên chuẩn
        self.assertEqual(file_code_to_s_name(1519), "S1519")
        self.assertEqual(file_code_to_s_name(447), "S0447")
        self.assertEqual(file_code_to_s_name(1), "S0001")

        # Float khi pandas đọc cột chứa dòng trống (NaN)
        self.assertEqual(file_code_to_s_name(1519.0), "S1519")
        self.assertEqual(file_code_to_s_name(447.0), "S0447")
        self.assertEqual(file_code_to_s_name(1.0), "S0001")

        # Chuỗi số nguyên và chuỗi số float
        self.assertEqual(file_code_to_s_name("1519"), "S1519")
        self.assertEqual(file_code_to_s_name("1519.0"), "S1519")
        self.assertEqual(file_code_to_s_name("447"), "S0447")
        self.assertEqual(file_code_to_s_name("447.0"), "S0447")

        # Chuỗi có tiền tố S
        self.assertEqual(file_code_to_s_name("S1519"), "S1519")
        self.assertEqual(file_code_to_s_name("s1519"), "S1519")
        self.assertEqual(file_code_to_s_name("S 1519"), "S1519")
        self.assertEqual(file_code_to_s_name("S1519.0"), "S1519")
        self.assertEqual(file_code_to_s_name("S0447"), "S0447")
        self.assertEqual(file_code_to_s_name("S447"), "S0447")

    def test_to_int_img(self):
        self.assertEqual(_to_int_img(925), 925)
        self.assertEqual(_to_int_img(925.0), 925)
        self.assertEqual(_to_int_img("925"), 925)
        self.assertEqual(_to_int_img("925.0"), 925)
        self.assertEqual(_to_int_img("003"), 3)
        self.assertEqual(_to_int_img(3.0), 3)

if __name__ == "__main__":
    unittest.main()
