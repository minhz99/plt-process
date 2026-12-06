import unittest
import pandas as pd
import numpy as np

from modules.kew.analyse_kew import detect_and_correct_ct_reversal, analyse_inps
from modules.report.gen_word import _compose_remarks_from_excel_fields
from modules.report.gen_excel_mba import _mba_extract


class TestCTReversalHandling(unittest.TestCase):
    def setUp(self):
        data = {
            "DATE": ["2026/07/22"] * 5,
            "TIME": ["10:00:00", "10:00:01", "10:00:02", "10:00:03", "10:00:04"],
            "AVG_A1[A]": [100.0, 102.0, 101.0, 99.0, 100.0],
            "AVG_A1[A]_min": [98.0, 100.0, 99.0, 97.0, 98.0],
            "AVG_A1[A]_max": [103.0, 105.0, 102.0, 101.0, 102.0],
            "AVG_P1[W]": [-50000.0, -51000.0, -49000.0, -50500.0, -49500.0],
            "AVG_P1[W]_min": [-52000.0, -53000.0, -50000.0, -51500.0, -50500.0],
            "AVG_P1[W]_max": [-48000.0, -49000.0, -47000.0, -48500.0, -47500.0],
            "AVG_P[W]": [-150000.0, -153000.0, -147000.0, -151500.0, -148500.0],
            "AVG_PF1[_]": [-0.95, -0.96, -0.94, -0.95, -0.95],
            "AVG_PF[_]": [-0.95, -0.96, -0.94, -0.95, -0.95],
            "AVG_Q[var]": [-30000.0, -31000.0, -29000.0, -30500.0, -29500.0],
            "AVG_VL1[V]": [380.0, 381.0, 379.0, 380.0, 380.5],
        }
        self.df_reversed = pd.DataFrame(data)

    def test_detect_and_correct_ct_reversal(self):
        df_corr, was_reversed, details = detect_and_correct_ct_reversal(self.df_reversed, auto_correct=True)
        self.assertTrue(was_reversed)
        self.assertIn("Pha 1 (P1 < 0)", details)
        self.assertIn("Tổng (P < 0)", details)
        self.assertGreater(df_corr["AVG_P1[W]"].mean(), 0)
        self.assertGreater(df_corr["AVG_P[W]"].mean(), 0)
        self.assertLessEqual(df_corr["AVG_P1[W]_min"].min(), df_corr["AVG_P1[W]_max"].max())

    def test_analyse_inps_with_ct_reversal(self):
        df_corr, _, _ = detect_and_correct_ct_reversal(self.df_reversed, auto_correct=True)
        stats = analyse_inps(df_corr)
        self.assertTrue(stats.get('_ct_reversed'))
        self.assertGreater(stats["AVG_P[W]"]["avg"], 0)

    def test_compose_remarks_without_ct_note(self):
        remarks = _compose_remarks_from_excel_fields(
            name="MBA T1",
            kind="mba",
            current_char="ổn định",
            u_min=378.0,
            u_max=382.0,
            delta_u=1.0,
            delta_i=3.0,
            p_kw=-150.0,
            cos_phi=-0.95,
            thd_max=2.5,
            tdd_max=4.0,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
        )
        self.assertNotIn("Lưu ý: Dữ liệu công suất ban đầu bị đấu ngược dây CT", remarks)

    def test_mba_extract_ct_reversal(self):
        out, warnings = _mba_extract(self.df_reversed)
        self.assertGreater(out["AVG_P[W]"].mean(), 0)
        self.assertGreater(out["AVG_PF"].mean(), 0)
        self.assertTrue(any("đấu ngược dây CT" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
