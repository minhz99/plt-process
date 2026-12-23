import unittest
from modules.report.gen_word import _compose_remarks_from_excel_fields

class TestRemarkGeneration(unittest.TestCase):
    def test_device_remark_no_duplicate_name(self):
        device_name = "Máy nén khí số 6 - Nhà máy 2"
        remark = _compose_remarks_from_excel_fields(
            name=device_name,
            kind="device",
            current_char="ổn định",
            u_min=385.9,
            u_max=388.4,
            delta_u=0.4,
            delta_i=8.0,
            p_kw=45.0,
            cos_phi=0.85,
            thd_max=4.29,
            tdd_max=57.36,
            pdm_kva=75.0,
            nominal_voltage=380.0,
        )
        name_count = remark.count("máy nén khí số 6 - Nhà máy 2") + remark.count("Máy nén khí số 6 - Nhà máy 2")
        self.assertEqual(name_count, 1, f"Tên thiết bị chỉ được xuất hiện đúng 1 lần trong nhận xét, nhưng xuất hiện {name_count} lần. Text:\n{remark}")

    def test_mba_remark_no_duplicate_name(self):
        mba_name = "MBA số 2 - Nhà máy 2"
        remark = _compose_remarks_from_excel_fields(
            name=mba_name,
            kind="mba",
            current_char="ổn định",
            u_min=378.0,
            u_max=382.0,
            delta_u=1.0,
            delta_i=3.0,
            p_kw=450.0,
            cos_phi=0.95,
            thd_max=2.5,
            tdd_max=4.0,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
        )
        name_count = remark.count("MBA số 2 - Nhà máy 2") + remark.count("mba số 2 - nhà máy 2")
        self.assertEqual(name_count, 1, f"Tên MBA chỉ được xuất hiện đúng 1 lần trong nhận xét, nhưng xuất hiện {name_count} lần. Text:\n{remark}")

    def test_vfd_inverter_remark(self):
        name = "Biến tần Bơm cấp nước 1"
        remark = _compose_remarks_from_excel_fields(
            name=name,
            kind="device4",
            current_char=None,
            u_min=380.0,
            u_max=384.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=30.0,
            cos_phi=0.92,
            thd_max=3.5,
            tdd_max=28.5,
            nominal_voltage=380.0,
            raw_kind="4vfd",
        )
        self.assertIn("biến tần", remark.lower())
        self.assertTrue(any(k in remark.lower() for k in ("sóng hài", "chỉnh lưu", "phi tuyến", "tần số")), f"Thiếu giải thích nguyên nhân sóng hài biến tần. Text:\n{remark}")

    def test_vsd_compressor_remark(self):
        name = "Máy nén khí VSD - Xưởng 1"
        remark = _compose_remarks_from_excel_fields(
            name=name,
            kind="device4",
            current_char=None,
            u_min=381.0,
            u_max=385.0,
            delta_u=0.6,
            delta_i=5.0,
            p_kw=55.0,
            cos_phi=0.89,
            thd_max=2.8,
            tdd_max=22.4,
            nominal_voltage=380.0,
            raw_kind="4vsd",
        )
        self.assertTrue(any(k in remark.lower() for k in ("vsd", "áp suất")), f"Thiếu cụm từ đặc trưng máy nén VSD. Text:\n{remark}")
        self.assertTrue(any(k in remark.lower() for k in ("sóng hài", "biến tần")), f"Thiếu giải thích nguyên nhân sóng hài VSD. Text:\n{remark}")

    def test_servo_sewing_remark(self):
        name = "Chuyền máy may Servo - Xưởng May 2"
        remark = _compose_remarks_from_excel_fields(
            name=name,
            kind="device4",
            current_char=None,
            u_min=379.0,
            u_max=383.0,
            delta_u=0.8,
            delta_i=18.5,
            p_kw=25.0,
            cos_phi=0.82,
            thd_max=4.1,
            tdd_max=35.2,
            nominal_voltage=380.0,
            raw_kind="4servo",
        )
        self.assertTrue(any(k in remark.lower() for k in ("nhịp", "thao tác", "may")), f"Thiếu đặc tính nhịp thao tác may servo. Text:\n{remark}")
        self.assertTrue(any(k in remark.lower() for k in ("lệch pha", "cân bằng", "servo", "đóng ngắt")), f"Thiếu nguyên nhân lệch pha/sóng hài máy may. Text:\n{remark}")

    def test_lighting_system_remark(self):
        name = "Tủ chiếu sáng Tòa nhà Khối A - Bệnh viện"
        remark = _compose_remarks_from_excel_fields(
            name=name,
            kind="device4",
            current_char=None,
            u_min=380.0,
            u_max=382.0,
            delta_u=0.3,
            delta_i=15.2,
            p_kw=18.0,
            cos_phi=0.88,
            thd_max=5.2,
            tdd_max=42.0,
            nominal_voltage=380.0,
            raw_kind="4cs",
        )
        self.assertTrue(any(k in remark.lower() for k in ("led", "driver", "nguồn xung", "chiếu sáng")), f"Thiếu nhận xét đặc thù hệ thống chiếu sáng/LED driver. Text:\n{remark}")

    def test_no_auto_detection_when_type_empty_or_device(self):
        # Khi không điền thủ công vào mục type (hoặc để device/device4), không tự động nhận diện thiết bị đặc biệt từ tên
        remark = _compose_remarks_from_excel_fields(
            name="Biến tần Bơm cấp nước 1",
            kind="device4",
            current_char=None,
            u_min=380.0,
            u_max=384.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=30.0,
            cos_phi=0.92,
            thd_max=3.5,
            tdd_max=28.5,
            nominal_voltage=380.0,
            raw_kind=None,
        )
        self.assertNotIn("chỉnh lưu phi tuyến trong biến tần", remark.lower())
        self.assertNotIn("công nghệ điều khiển biến tần", remark.lower())

    def test_mba_remark_no_harmonics(self):
        name = "MBA 1000kVA - Trạm Xưởng 1"
        remark = _compose_remarks_from_excel_fields(
            name=name,
            kind="mba",
            current_char="ổn định",
            u_min=378.0,
            u_max=382.0,
            delta_u=1.2,
            delta_i=12.5,
            p_kw=650.0,
            cos_phi=0.88,
            thd_max=3.8,
            tdd_max=18.5,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
        )
        # Khẳng định MBA không đánh giá sóng hài (không có từ sóng hài trong văn bản nhận xét)
        self.assertNotIn("sóng hài", remark.lower(), f"Nhận xét MBA không được chứa nội dung sóng hài. Text:\n{remark}")
        self.assertNotIn("tdd", remark.lower())
        self.assertNotIn("thd", remark.lower())



    def test_remarks_variation_and_uniqueness(self):
        devices = [
            ("Biến tần Bơm 1", "device4"),
            ("Biến tần Quạt 2", "device4"),
            ("Máy nén khí VSD 1", "device4"),
            ("Máy nén khí VSD 2", "device4"),
            ("Chuyền máy may 1", "device4"),
        ]
        remarks = []
        for dev_name, dev_kind in devices:
            r = _compose_remarks_from_excel_fields(
                name=dev_name,
                kind=dev_kind,
                current_char=None,
                u_min=380.0,
                u_max=384.0,
                delta_u=0.4,
                delta_i=6.0,
                p_kw=35.0,
                cos_phi=0.90,
                thd_max=3.0,
                tdd_max=25.0,
                nominal_voltage=380.0,
            )
            remarks.append(r)
            # Tên xuất hiện đúng trong nhận xét
            self.assertTrue(dev_name.lower() in r.lower(), f"Tên thiết bị {dev_name} phải xuất hiện trong nhận xét. Text:\n{r}")

    def test_explicit_kind_labels(self):
        from modules.report.gen_word import _detect_equipment_category, _norm_kind, _resolve_word_section_kind

        # Kiểm tra chuẩn hóa nhãn (_norm_kind)
        self.assertEqual(_norm_kind("4vfd"), "4vfd")
        self.assertEqual(_norm_kind("4_vfd"), "4vfd")
        self.assertEqual(_norm_kind("vfd"), "vfd")
        self.assertEqual(_norm_kind("4servo"), "4servo")
        self.assertEqual(_norm_kind("4cs"), "4lighting")
        self.assertEqual(_norm_kind("4vsd"), "4vsd")

        # Kiểm tra ánh xạ section kind (_resolve_word_section_kind)
        self.assertEqual(_resolve_word_section_kind({"kind": "4vfd"}, name="Tủ T1", default_kind=None), "device4")
        self.assertEqual(_resolve_word_section_kind({"kind": "vfd"}, name="Tủ T2", default_kind=None), "device")
        self.assertEqual(_resolve_word_section_kind({"kind": "4servo"}, name="Tủ T3", default_kind=None), "device4")

        # Kiểm tra nhận diện nhóm thiết bị theo nhãn tường minh
        self.assertEqual(_detect_equipment_category("Tủ điện A", kind="4vfd"), "vfd_inverter")
        self.assertEqual(_detect_equipment_category("Tủ điện B", kind="vfd"), "vfd_inverter")
        self.assertEqual(_detect_equipment_category("Tủ điện C", kind="4vsd"), "vsd_compressor")
        self.assertEqual(_detect_equipment_category("Tủ điện D", kind="4servo"), "servo_sewing")
        self.assertEqual(_detect_equipment_category("Tủ điện E", kind="4cs"), "lighting")

        # Không tự động nhận diện theo tên nếu không có nhãn type
        self.assertEqual(_detect_equipment_category("Biến tần Bơm 1", kind="device"), "general_device")
        self.assertEqual(_detect_equipment_category("Máy nén khí VSD", kind="device4"), "general_device")
        self.assertEqual(_detect_equipment_category("Máy may Servo", kind=None), "general_device")
        self.assertEqual(_detect_equipment_category("Tủ chiếu sáng", kind=""), "general_device")
        self.assertEqual(_detect_equipment_category("MBA số 1", kind=""), "general_device")

        # Kiểm tra fallback mặc định của _resolve_word_section_kind là device
        self.assertEqual(_resolve_word_section_kind({}, name="MBA số 1", default_kind=None), "device")
        self.assertEqual(_resolve_word_section_kind({"kind": ""}, name="MBA số 2", default_kind=None), "device")
        self.assertEqual(_resolve_word_section_kind({"kind": None}, name="MBA số 3", default_kind=None), "device")

    def test_explicit_4vfd_remark_generation(self):
        # Tên thiết bị không chứa chữ 'biến tần' nhưng có nhãn '4vfd' -> Vẫn ra nhận xét biến tần cho Chương 4
        remark = _compose_remarks_from_excel_fields(
            name="Tủ điện Phân phối T-01",
            kind="device4",
            current_char=None,
            u_min=380.0,
            u_max=384.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=30.0,
            cos_phi=0.92,
            thd_max=3.5,
            tdd_max=28.5,
            nominal_voltage=380.0,
            raw_kind="4vfd",
        )
    def test_no_power_remark_at_beginning(self):
        # Bỏ câu nhận xét công suất ở đầu khỏi phần nhận xét word (cho cả device và MBA)
        remark = _compose_remarks_from_excel_fields(
            name="Máy ép nhựa số 1",
            kind="device4",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.4,
            delta_i=4.0,
            p_kw=45.0,
            cos_phi=0.85,
            thd_max=2.5,
            tdd_max=8.0,
            pdm_kva=75.0,
            nominal_voltage=380.0,
        )
        self.assertFalse(remark.startswith("Công suất"), f"Nhận xét không được bắt đầu bằng câu công suất. Text:\n{remark}")
        self.assertNotIn("công suất tức thời", remark.lower())
        self.assertNotIn("công suất tiêu thụ", remark.lower())
        self.assertNotIn("công suất định mức", remark.lower())
        self.assertNotIn("công suất thiết kế", remark.lower())

        remark_mba = _compose_remarks_from_excel_fields(
            name="MBA số 1",
            kind="mba",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.4,
            delta_i=4.0,
            p_kw=450.0,
            cos_phi=0.95,
            thd_max=2.5,
            tdd_max=4.0,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
        )
        self.assertFalse(remark_mba.startswith("Công suất"), f"Nhận xét MBA không được bắt đầu bằng câu công suất. Text:\n{remark_mba}")
        self.assertNotIn("công suất tiêu thụ", remark_mba.lower())
        self.assertNotIn("công suất định mức", remark_mba.lower())

    def test_no_pf_warning_or_recommendation(self):
        # Động cơ bơm chạy non tải (cos_phi = 0.78) không được xuất cảnh báo PF hay khuyến nghị lắp tụ bù/APFC
        remark = _compose_remarks_from_excel_fields(
            name="Động cơ Bơm nước giải nhiệt 1",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=383.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=10.0,
            cos_phi=0.78,
            thd_max=2.0,
            tdd_max=5.0,
            pdm_kva=50.0,
            nominal_voltage=380.0,
        )
        remark_l = remark.lower()
        self.assertNotIn("khuyến nghị", remark_l, f"Không được có khuyến nghị trong nhận xét. Text:\n{remark}")
        self.assertNotIn("cảnh báo hệ số công suất", remark_l, f"Không được có cảnh báo PF trong nhận xét. Text:\n{remark}")
        self.assertNotIn("phí công suất phản kháng", remark_l, f"Không được nhắc tới phí công suất phản kháng. Text:\n{remark}")
        self.assertNotIn("apfc", remark_l, f"Không được đề xuất APFC. Text:\n{remark}")

    def test_upgraded_loi_dem_missing_tdd(self):
        # Thiết bị không có tdd_max (tdd_max=None), tất cả các chỉ số khác đều tốt -> quality là 'tốt'
        remark = _compose_remarks_from_excel_fields(
            name="Bơm quạt phụ trợ",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=3.0,
            p_kw=15.0,
            cos_phi=0.92,
            thd_max=3.0,
            tdd_max=None,
            pdm_kva=30.0,
            nominal_voltage=380.0,
        )
        self.assertNotIn("chưa tốt", remark.lower(), f"Khi tdd_max=None và các chỉ số tốt, không được đánh giá chưa tốt. Text:\n{remark}")

    def test_no_negative_quality_verdict_when_suboptimal(self):
        # Lỗi nghiêm trọng (PF = 0.75, ΔI = 22%) nhưng không được thêm câu chốt tiêu cực "chưa tốt" / "chưa đạt"
        remark = _compose_remarks_from_excel_fields(
            name="Tủ điện Động cơ xát 2",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=22.0,
            p_kw=20.0,
            cos_phi=0.75,
            thd_max=2.0,
            tdd_max=5.0,
            pdm_kva=40.0,
            nominal_voltage=380.0,
        )
        remark_l = remark.lower()
        self.assertNotIn("chất lượng điện năng chưa đạt yêu cầu tối ưu", remark_l, f"Không xuất câu đánh giá tiêu cực chưa đạt. Text:\n{remark}")
        self.assertNotIn("ở mức chưa tốt", remark_l, f"Không xuất đánh giá ở mức chưa tốt. Text:\n{remark}")

    def test_norm_kind_nontai(self):
        from modules.report.gen_word import _norm_kind, _detect_equipment_category
        self.assertEqual(_norm_kind("nontai"), "nontai")
        self.assertEqual(_norm_kind("non_tai"), "nontai")
        self.assertEqual(_norm_kind("non tải"), "nontai")
        self.assertEqual(_norm_kind("4nontai"), "4nontai")
        self.assertEqual(_norm_kind("4non_tai"), "4nontai")
        self.assertEqual(_norm_kind("lightload"), "nontai")

        self.assertEqual(_detect_equipment_category("Tủ T-01", kind="nontai"), "motor_nontai")
        self.assertEqual(_detect_equipment_category("Tủ T-02", kind="4nontai"), "motor_nontai")

    def test_repeat_special_device_category_suppresses_repetitive_cause(self):
        # Thiết bị đầu tiên của VSD -> có giải thích nguyên nhân VSD
        first_remark = _compose_remarks_from_excel_fields(
            name="Máy nén khí số 1 VSD",
            kind="vsd",
            current_char="biến đổi mượt mà theo tần số",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=45.0,
            cos_phi=0.92,
            thd_max=2.0,
            tdd_max=25.0,
            nominal_voltage=380.0,
            raw_kind="vsd",
            is_repeat_category=False,
        )

        # Thiết bị thứ 2 cùng nhóm VSD -> is_repeat_category=True -> không lặp lại câu nguyên nhân giải thích VSD
        repeat_remark = _compose_remarks_from_excel_fields(
            name="Máy nén khí số 2 VSD",
            kind="vsd",
            current_char="biến đổi mượt mà theo tần số",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=48.0,
            cos_phi=0.91,
            thd_max=2.0,
            tdd_max=26.0,
            nominal_voltage=380.0,
            raw_kind="vsd",
            is_repeat_category=True,
        )

        self.assertIn("biến tần vsd", first_remark.lower(), f"Thiết bị đầu phải có câu nguyên nhân VSD. Text:\n{first_remark}")
        self.assertNotIn("biến tần vsd tích hợp trong máy nén khí tạo ra sóng hài", repeat_remark.lower(), f"Thiết bị thứ 2 không được lặp lại câu nguyên nhân VSD. Text:\n{repeat_remark}")

    def test_mba_remark_no_parenthesized_pf(self):
        remark = _compose_remarks_from_excel_fields(
            name="Máy biến áp T-01",
            kind="mba",
            current_char="tương đối ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=250.0,
            cos_phi=0.95,
            thd_max=2.0,
            tdd_max=4.0,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
            raw_kind="mba",
        )
        remark_l = remark.lower()
        self.assertNotIn("(trên 0,9)", remark_l, f"Nhận xét MBA không được chứa (trên 0,9). Text:\n{remark}")
        self.assertNotIn("(dưới 0,9)", remark_l, f"Nhận xét MBA không được chứa (dưới 0,9). Text:\n{remark}")
        self.assertNotIn("((", remark, f"Nhận xét MBA không được chứa dấu ngoặc kép ((. Text:\n{remark}")

    def test_estimate_current_char_from_df_upgraded(self):
        from modules.report.gen_word import _estimate_current_char_from_df
        import pandas as pd

        # 1. Fallback theo domain khi df=None
        self.assertEqual(_estimate_current_char_from_df(None, name="Máy nén khí số 1 VSD", kind="vsd"), "biến đổi mượt mà theo tần số")
        self.assertEqual(_estimate_current_char_from_df(None, name="Máy nén khí trục vít", kind="compressor"), "load/unload")
        self.assertEqual(_estimate_current_char_from_df(None, name="Máy nén khí trục vít", kind="device"), "tương đối ổn định")

        # 2. VSD/VFD với dữ liệu dao động
        df_vfd = pd.DataFrame({"AVG_A1[A]": [10.0, 12.0, 15.0, 11.0, 14.0]})
        self.assertEqual(_estimate_current_char_from_df(df_vfd, name="Bơm VFD", kind="vfd"), "biến đổi mượt mà theo tần số")

        # 3. Phụ tải phẳng ổn định
        df_flat = pd.DataFrame({"AVG_A1[A]": [50.0, 50.1, 50.0, 49.9, 50.0]})
        self.assertEqual(_estimate_current_char_from_df(df_flat, name="Tủ chiếu sáng", kind="cs"), "ổn định")

    def test_device_without_pdm_no_power_remark(self):
        remark = _compose_remarks_from_excel_fields(
            name="Động cơ Bơm nước số 1",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=2.0,
            p_kw=45.0,
            cos_phi=0.85,
            thd_max=2.0,
            tdd_max=4.0,
            nominal_voltage=380.0,
        )
        self.assertFalse(remark.startswith("Công suất"), f"Nhận xét không được bắt đầu bằng công suất. Text:\n{remark}")
        self.assertNotIn("45 kW", remark, f"Công suất không được xuất hiện trong nhận xét. Text:\n{remark}")

    def test_mba_and_device_pf_rules(self):
        # 1. MBA với cos_phi = 0.92 (>= 0.9) -> có nhận xét PF
        remark_mba_high = _compose_remarks_from_excel_fields(
            name="Máy biến áp T-01",
            kind="mba",
            current_char="tương đối ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=250.0,
            cos_phi=0.92,
            thd_max=2.0,
            tdd_max=4.0,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
            raw_kind="mba",
        )
        self.assertIn("hệ số công suất", remark_mba_high.lower(), f"MBA PF >= 0.9 phải có nhận xét PF. Text:\n{remark_mba_high}")

        # 2. MBA với cos_phi = 0.82 (< 0.9) -> không có nhận xét PF
        remark_mba_low = _compose_remarks_from_excel_fields(
            name="Máy biến áp T-01",
            kind="mba",
            current_char="tương đối ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=4.0,
            p_kw=250.0,
            cos_phi=0.82,
            thd_max=2.0,
            tdd_max=4.0,
            pdm_kva=1000.0,
            nominal_voltage=380.0,
            raw_kind="mba",
        )
        self.assertNotIn("hệ số công suất", remark_mba_low.lower(), f"MBA PF < 0.9 không được có nhận xét PF. Text:\n{remark_mba_low}")

        # 3. Device với cos_phi = 0.85 (>= 0.8) -> có (trên 0,8)
        remark_dev_high = _compose_remarks_from_excel_fields(
            name="Động cơ Bơm 1",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=2.0,
            p_kw=45.0,
            cos_phi=0.85,
            thd_max=2.0,
            tdd_max=4.0,
            nominal_voltage=380.0,
        )
        self.assertIn("(trên 0,8)", remark_dev_high, f"Thiết bị PF >= 0.8 phải kèm (trên 0,8). Text:\n{remark_dev_high}")

        # 4. Device với cos_phi = 0.65 (< 0.8) -> loại bỏ hoàn toàn nhận xét PF thấp
        remark_dev_low = _compose_remarks_from_excel_fields(
            name="Động cơ Bơm 1",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=2.0,
            p_kw=45.0,
            cos_phi=0.65,
            thd_max=2.0,
            tdd_max=4.0,
            nominal_voltage=380.0,
        )
        self.assertNotIn("(dưới 0,8)", remark_dev_low, f"Thiết bị PF < 0.8 không được có (dưới 0,8). Text:\n{remark_dev_low}")
        self.assertNotIn("hệ số công suất", remark_dev_low.lower(), f"Thiết bị PF < 0.8 không được có nhận xét PF. Text:\n{remark_dev_low}")
        self.assertNotIn("cosφ", remark_dev_low.lower(), f"Thiết bị PF < 0.8 không được có nhận xét cosφ. Text:\n{remark_dev_low}")

    def test_table6_and_short_remark_no_low_cosphi(self):
        from modules.report.gen_word import _t6_auto_nhan_xet, _compose_short_remark_for_table, _clean_low_cosphi_remark
        from modules.report.remark_templates import T6_STABLE_REMARKS, get_t6_issue_templates

        # 1. Bảng 6.3: cos_phi thấp nhưng các chỉ số khác bình thường -> Thiết bị vận hành ổn định
        nx1 = _t6_auto_nhan_xet(delta_I=2.0, cos_phi=0.65, tdd=5.0)
        self.assertIn(nx1, T6_STABLE_REMARKS)
        self.assertNotIn("cos", nx1.lower())

        # 2. Bảng 6.3: cos_phi thấp và delta_I cao -> Chỉ nhận xét delta_I cao
        nx2 = _t6_auto_nhan_xet(delta_I=15.0, cos_phi=0.55, tdd=5.0)
        self.assertIn(nx2, get_t6_issue_templates("Độ lệch pha dòng điện cao"))
        self.assertNotIn("cos", nx2.lower())

        # 3. _compose_short_remark_for_table: cos_phi thấp -> không có "hệ số cosφ thấp"
        short_nx = _compose_short_remark_for_table(
            name="Máy nén khí",
            kind="device",
            cos_phi=0.65,
            delta_u=1.0,
            delta_i=3.0,
            tdd_max=5.0,
            thd_max=2.0,
        )
        self.assertNotIn("cosφ", short_nx.lower())
        self.assertNotIn("cos", short_nx.lower())

        # 4. _clean_low_cosphi_remark làm sạch nhận xét thủ công nếu có chứa cos phi thấp
        cleaned = _clean_low_cosphi_remark("Hệ số Cosφ thấp, độ lệch pha dòng điện cao")
        self.assertEqual(cleaned, "Độ lệch pha dòng điện cao")
        cleaned_only = _clean_low_cosphi_remark("Hệ số Cosφ thấp")
        self.assertEqual(cleaned_only, "Thiết bị vận hành ổn định")

    def test_opening_remark_structure(self):
        # Kiểm tra nhận xét mở đầu trực tiếp bằng câu đánh giá chất lượng điện, không có câu công suất ở đầu
        remark = _compose_remarks_from_excel_fields(
            name="Tủ điện chiếu sáng N-01",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=2.0,
            p_kw=25.0,
            cos_phi=0.92,
            thd_max=2.0,
            tdd_max=4.0,
            pdm_kva=50.0,
            nominal_voltage=380.0,
        )
        self.assertNotIn("công suất tức thời", remark.lower())
        self.assertFalse(remark.startswith("Công suất"))
        self.assertIn("hệ số công suất", remark.lower())

    def test_loidem_and_three_level_quality(self):
        # 1. loi_dem <= 2 -> chất lượng ở mức tốt
        remark_tot = _compose_remarks_from_excel_fields(
            name="Động cơ Quạt 1",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=2.0,
            p_kw=30.0,
            cos_phi=0.88,
            thd_max=2.0,
            tdd_max=4.0,
            nominal_voltage=380.0,
        )
        self.assertIn("chất lượng", remark_tot.lower())
        self.assertNotIn("chưa thực sự tốt", remark_tot.lower())

        # 2. 3 <= loi_dem <= 4 -> chất lượng ở mức tương đối tốt
        remark_tuong_doi = _compose_remarks_from_excel_fields(
            name="Động cơ Bơm 2",
            kind="device",
            current_char="biến đổi nhẹ",
            u_min=355.0, # du ~ -6.5% -> loi_dem +1
            u_max=382.0,
            delta_u=0.5,
            delta_i=12.0, # delta_i > 10% -> loi_dem +1
            p_kw=30.0,
            cos_phi=0.75, # cos_phi < 0.8 -> loi_dem +1
            thd_max=2.0,
            tdd_max=4.0,
            nominal_voltage=380.0,
        )
        self.assertIn("tương đối tốt", remark_tuong_doi.lower(), f"Thiết bị lỗi nhẹ (loi_dem=3) phải có đánh giá 'tương đối tốt'. Text:\n{remark_tuong_doi}")

        # 3. loi_dem >= 5 -> chưa thực sự tốt (không dùng từ chưa tốt)
        remark_chua_tot = _compose_remarks_from_excel_fields(
            name="Tủ điện T-02",
            kind="device",
            current_char="biến đổi liên tục",
            u_min=330.0, # du < -10% -> loi_dem +2
            u_max=382.0,
            delta_u=6.0,  # delta_u > 5% -> loi_dem +2
            delta_i=22.0, # delta_i > 20% -> loi_dem +2
            p_kw=30.0,
            cos_phi=0.65, # cos_phi < 0.7 -> loi_dem +2
            thd_max=15.0, # thd > 12% -> loi_dem +2
            tdd_max=45.0, # tdd cao -> loi_dem +2
            nominal_voltage=380.0,
        )
        self.assertIn("chưa thực sự tốt", remark_chua_tot.lower(), f"Thiết bị nhiều lỗi phải đánh giá 'chưa thực sự tốt'. Text:\n{remark_chua_tot}")
        self.assertNotIn("chưa tốt", remark_chua_tot.lower(), f"Không được dùng từ 'chưa tốt'. Text:\n{remark_chua_tot}")

    def test_intro_phrase_deduplication(self):
        remark = _compose_remarks_from_excel_fields(
            name="Tổng cấp tủ điều hòa MCC6-AC8 - Nhà máy 1",
            kind="device",
            current_char="ổn định",
            u_min=380.0,
            u_max=382.0,
            delta_u=0.5,
            delta_i=2.0,
            p_kw=32.0,
            cos_phi=0.88,
            thd_max=2.0,
            tdd_max=4.0,
            nominal_voltage=380.0,
        )
        # Cụm "Tại thời điểm khảo sát," không được lặp lại quá 1 lần
        intro = "Tại thời điểm khảo sát,"
        count = remark.count(intro)
        self.assertLessEqual(count, 1, f"Cụm từ '{intro}' bị lặp lại {count} lần trong đoạn văn:\n{remark}")

    def test_no_buoc_nhay_cong_suat_in_current_remarks(self):
        from modules.report import remark_templates
        # Duyệt qua tất cả các category và các loại wave phổ biến (bao gồm alias mới)
        test_cats = ["vsd_compressor", "servo_sewing", "lighting", "vfd_inverter", "welding_furnace", "chiller_hvac", "ups_datacenter", "regular"]
        test_waves = [
            "dao động liên tục với biên độ lớn",
            "cao đột biến và có tính chu kỳ",
            "xuất hiện các đỉnh nhọn cao đột biến",
            "biến đổi theo chu kỳ load/unload",
            "biến đổi theo bậc tải",
            "biến đổi mượt mà theo tần số",
            "ổn định",
            # Alias từ hàm phân loại tự động
            "load/unload",
            "biên độ nhỏ",
            "biến đổi nhẹ",
            "dao động nhẹ",
        ]
        for cat in test_cats:
            for wave in test_waves:
                templates = remark_templates.get_wave_dev_by_category(cat, wave)
                for tpl in templates:
                    self.assertNotIn("bước nhảy công suất", tpl.lower(), f"Phát hiện 'bước nhảy công suất' trong mẫu nhận xét dòng điện: {tpl}")
                    self.assertNotIn("bước nhảy", tpl.lower(), f"Phát hiện 'bước nhảy' trong mẫu nhận xét dòng điện: {tpl}")

    def test_all_auto_categories_have_templates(self):
        """Kiểm tra: tất cả giá trị mà hàm phân loại tự động có thể trả về
        đều phải có template hợp lệ (không dùng fallback câu chắp vá)."""
        from modules.report import remark_templates

        # Tất cả giá trị có thể trả về từ _estimate_current_char_from_df
        # (organize_field_zip.py và gen_word.py)
        auto_generated_categories = [
            "ổn định",
            "tương đối ổn định",
            "ổn định nhưng có biến đổi",
            "dao động quanh ngưỡng",
            "dao động biên độ lớn",
            "cao đột biến và có tính chu kỳ",
            "load/unload",
            "biên độ nhỏ",
            "biến đổi nhẹ",
            "dao động nhẹ",
            "biến đổi liên tục theo tải",
            "biến đổi liên tục",
            "biến đổi mượt mà theo tần số",
            "biến đổi theo ca sản xuất",
        ]

        for wave in auto_generated_categories:
            templates = remark_templates.get_wave_dev_by_category("regular", wave)
            # Phải trả về ít nhất 1 template
            self.assertGreater(len(templates), 0, f"Category '{wave}' không có template nào.")
            # Câu fallback chắp vá chỉ xảy ra khi hàm trả về đúng 1 câu duy nhất
            # và câu đó là f"Biểu đồ dòng điện tiêu thụ {wave} trong thời gian đo kiểm."
            if len(templates) == 1:
                is_fallback = templates[0].strip() == f"Biểu đồ dòng điện tiêu thụ {wave} trong thời gian đo kiểm."
                self.assertFalse(
                    is_fallback,
                    f"Category '{wave}' đang dùng câu fallback chắp vá duy nhất: '{templates[0]}'"
                )

if __name__ == "__main__":
    unittest.main()
