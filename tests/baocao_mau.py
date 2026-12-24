"""Sinh dữ liệu tổng hợp cho test báo cáo KTNL (không có dữ liệu thật).

Tên file không bắt đầu bằng ``test_`` nên pytest không thu thập.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.shared import Cm, Inches
from PIL import Image

from modules.baocao_ktnl import ho_so
from modules.ktnl import xlsx_template

TEN = "Cơ sở Ví dụ Alpha"
TEN_TU_VAN = "Công ty Tư vấn Ví dụ"
DIA_CHI_TU_VAN = "Số 2 đường Ví dụ"
NHAN_XET_KEW = "Nhận xét KEW giả: phụ tải của Công ty tại nhà máy vận hành ổn định, cosφ đạt 0,95."


def png(path, mau, size=(120, 80)) -> bytes:
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    Image.new("RGB", size, mau).save(str(path), "PNG")
    return Path(path).read_bytes()


def _style(doc, name):
    try:
        return doc.styles[name]
    except KeyError:
        return doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)


def _bang(doc, rows=2, cols=3):
    t = doc.add_table(rows=rows, cols=cols)
    for r in range(rows):
        for c in range(cols):
            t.cell(r, c).text = f"ô {r}.{c}"
    return t


def kew_gia(folder) -> dict:
    """Ba docx KEW giả; trả {'anh': [bytes], 'nhan_xet': [chữ]}."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    anh, nhan_xet = [], []
    for so, mau in ((4, (200, 10, 10)), (5, (10, 200, 10))):
        data = png(folder / "_anh" / f"kew{so}.png", mau)
        anh.append(data)
        d = Document()
        _style(d, "Danh mục hình")
        d.add_heading(f"Thiết bị đo giả chương {so}", level=2)
        d.add_picture(str(folder / "_anh" / f"kew{so}.png"), width=Inches(2))
        d.add_paragraph(f"Hình {so}.1. Kết quả đo thiết bị giả {so}", style="Danh mục hình")
        d.add_paragraph(f"Bảng {so}.1. Thông số hoạt động giả {so}", style="Caption")
        _bang(d)
        text = f"{NHAN_XET_KEW} Mã đoạn {so}."
        nhan_xet.append(text)
        d.add_paragraph(text)
        d.add_section()  # sectPr nằm trong một đoạn
        d.add_paragraph(f"Đoạn sau ngắt phần {so}.")
        d.save(str(folder / f"chapter{so}.docx"))
    d = Document()
    sec = d.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Cm(29.7), Cm(21)
    d.add_paragraph("Bảng 6.3. Tổng hợp kết quả đo kiểm giả", style="Caption")
    _bang(d, 3, 8)
    d.save(str(folder / "table6.docx"))
    return {"anh": anh, "nhan_xet": nhan_xet}


def du_an(folder, nganh="nha_may", *, co_kew=True) -> dict:
    """Dự án đầy đủ: DLNL, GP, KEW giả, ảnh. Trả thông tin để đối chiếu."""
    folder = str(folder)
    ho_so.tao(folder)
    xlsx_template.write_dlnl_template(os.path.join(folder, "nguon", "dlnl.xlsx"))
    xlsx_template.write_gp_template(os.path.join(folder, "nguon", "gp.xlsx"))
    info = kew_gia(os.path.join(folder, "nguon", "kew")) if co_kew else {"anh": [], "nhan_xet": []}
    anh = []
    for i, muc in enumerate(("bia", "mat_bang", "so_do_to_chuc", "so_do_dien", "chung_chi_ktv")):
        png(os.path.join(folder, "anh", f"{muc}.png"), (20 * i, 90, 160))
        anh.append({"file": f"anh/{muc}.png", "muc": muc, "chu_thich": None, "thu_tu": None})

    ten = {"benh_vien": "Bệnh viện Ví dụ Alpha", "toa_nha": "Tòa nhà Ví dụ Alpha"}.get(nganh, TEN)
    h = ho_so.rong()
    h["nganh"] = nganh
    h["nganh_nghe"] = "dịch vụ ví dụ"
    h["thong_tin_chung"].update(
        ten=ten, ten_ngan="Alpha", dia_chi="Số 1 đường Ví dụ", nguoi_dai_dien="Người Ví Dụ",
        chuc_vu="Giám đốc", dien_thoai="000", email="vi-du@example.com", ma_so_thue="000",
        nam_hoat_dong=2010, dien_tich_m2=5000, so_lao_dong=120, ngay_bao_cao="2026-12-20",
        ngay_khao_sat_tu="2026-11-01", ngay_khao_sat_den="2026-11-05", nam_co_so=2025,
        ty_gia_usd=25000, gioi_thieu="Cơ sở ví dụ được thành lập để thử nghiệm.",
        lich_su="Quá trình phát triển ví dụ qua các giai đoạn.")
    h["don_vi_tu_van"].update(ten=TEN_TU_VAN, dia_chi=DIA_CHI_TU_VAN, nguoi_dai_dien="Đại Diện Ví Dụ",
                              chuc_vu="Giám đốc", dien_thoai="111", email="tv@example.com")
    h["kiem_toan_vien"] = [{"ten": "Kiểm Toán Ví Dụ", "vai_tro": "Trưởng nhóm",
                            "so_chung_chi": "VD-001"}]
    h["nhom_co_so"] = [{"ten": "Cán Bộ Ví Dụ", "chuc_vu": "Kỹ thuật"}]
    h["pham_vi"] = ["Toàn bộ hệ thống điện của cơ sở"]
    h["thiet_bi_do"] = [{"ten": "Máy đo ví dụ", "ma_hieu": "M1", "so_luong": 1, "nuoc_sx": "Nhật"}]
    tb = lambda ten, ht, p, do=None: {
        "ten": ten, "he_thong": ht, "so_luong": 2, "p_dinh_muc_kw": p, "p_do_kw": do,
        "gio_ngay": 16, "ngay_nam": 300, "he_so_su_dung": 0.7, "khu_vuc": "Khu A"}
    h["thiet_bi"] = [tb("Điều hòa mẫu", "dieu_hoa", 30), tb("Bơm mẫu", "bom", 45, 20),
                     tb("Máy nén mẫu", "khi_nen", 75, 60), tb("Đèn mẫu", "chieu_sang", 5)]
    h["nhien_lieu"] = [{"loai": "Dầu DO", "luong_nam": 10, "don_vi": "tấn", "don_gia": 19000}]
    h["khao_sat"] = ["Ghi nhận ví dụ khi khảo sát"]
    h["van_hanh"] = [{"khu_vuc": "Khu A", "gio_ngay": 16, "ngay_nam": 300, "ghi_chu": "hai ca"}]
    h["cong_doan"] = [{"ten": "Công đoạn 1", "mo_ta": "mô tả", "nang_luong": ["điện"],
                       "dau_vao": ["vào"], "dau_ra": ["ra"], "tiem_nang": "giảm thời gian chạy không tải"}]
    h["may_bien_ap"] = [{"ten": "MBA 1", "s_kva": 1000, "dien_ap_vao": "22kV", "dien_ap_ra": "0,4kV",
                         "so_luong": 1, "p0_kw": 1.5, "pk_kw": 10, "tai_pct": 60}]
    h["may_phat"] = [{"ten": "MP 1", "s_kva": 500, "so_luong": 1}]
    h["chieu_sang_do"] = [{"khu_vuc": "Phòng 1", "lux_do": 150, "lux_yeu_cau": 300}]
    h["dung_cu_do"] = [{"he_thong": "dien", "mo_ta": "Công tơ tổng"}]
    h["qlnl"].update(chinh_sach=2, to_chuc=1, dong_luc=1, do_luong=2, truyen_thong=1, dau_tu=3,
                     nhan_xet="Cần lập ban quản lý năng lượng.")
    h["giai_phap_da_lam"] = [{"ten": "Thay đèn", "mo_ta": "đã thay một phần"}]
    h["ke_hoach"] = [{"giai_phap": 1, "bat_dau": "Q1/2027", "ket_thuc": "Q2/2027",
                      "phu_trach": "Kỹ thuật"}]
    h["anh"] = anh
    h["tep"].update(dlnl="nguon/dlnl.xlsx", gp="nguon/gp.xlsx",
                    kew_ket_qua="nguon/kew" if co_kew else None)
    ho_so.ghi(folder, h)
    info["ho_so"] = h
    info["folder"] = folder
    return info


# ── đọc docx ──

def chu(el) -> str:
    return "".join((t.text or "") if t.tag == qn("w:t") else " "
                   for t in el.iter(qn("w:t"), qn("w:br")))


def de_muc(doc) -> list[tuple[int, str]]:
    levels = {doc.styles[f"heading {n}"].style_id: n for n in (1, 2, 3)}
    out = []
    for p in doc.element.body.iter(qn("w:p")):
        st = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
        if st is not None and st.get(qn("w:val")) in levels:
            out.append((levels[st.get(qn("w:val"))], " ".join(chu(p).split())))
    return out


def truong(p):
    """(lệnh, chữ kết quả) của các trường phức nằm gọn trong một đoạn."""
    instr, result, state = "", "", None
    for el in p.iter(qn("w:fldChar"), qn("w:instrText"), qn("w:t")):
        if el.tag == qn("w:fldChar"):
            kind = el.get(qn("w:fldCharType"))
            if kind == "begin":
                instr, result, state = "", "", "instr"
            elif kind == "separate":
                state = "result"
            elif kind == "end" and state:
                yield instr.strip(), result
                state = None
        elif el.tag == qn("w:instrText") and state == "instr":
            instr += el.text or ""
        elif el.tag == qn("w:t") and state == "result":
            result += el.text or ""


def chu_thich(doc) -> list[tuple[str, str, str]]:
    """(tên SEQ, số lưu sẵn, cả đoạn) theo thứ tự tài liệu."""
    out = []
    for p in doc.element.body.iter(qn("w:p")):
        for instr, value in truong(p):
            m = re.match(r"SEQ\s+(\S+)", instr)
            if m:
                out.append((m.group(1), value, " ".join(chu(p).split())))
    return out


def moi_chu(doc) -> list[str]:
    """Chữ của mọi đoạn: thân, bảng, header, footer."""
    roots = [doc.element.body]
    for rel in doc.part.rels.values():
        if not rel.is_external and rel.reltype.endswith(("/header", "/footer")):
            roots.append(rel.target_part.element)
    return [chu(p) for root in roots for p in root.iter(qn("w:p"))]


def bang_sau(doc, tieu_de: str) -> list[list[str]]:
    """Bảng ngay sau chú thích có chứa `tieu_de`."""
    cho = False
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            if el.find(f".//{qn('w:hyperlink')}") is None and re.match(r"^Bảng \w+\.\d+\.", chu(el)):
                cho = tieu_de in chu(el)
        elif el.tag == qn("w:tbl") and cho:
            return [[" ".join(chu(c).split()) for c in tr.findall(qn("w:tc"))]
                    for tr in el.findall(qn("w:tr"))]
    raise AssertionError(f"không thấy bảng '{tieu_de}'")


def sha_media(path) -> set[str]:
    with zipfile.ZipFile(path) as z:
        return {hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
                if n.startswith("word/media/")}


def mo(path):
    with open(path, "rb") as f:
        return Document(io.BytesIO(f.read()))


# ── đợt 2: máy chủ Chat Completions giả và dự án nhỏ cho AI ──
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CAU_AN_TOAN = "Cần theo dõi thêm số liệu vận hành trước khi kết luận. "


class MayChuGia:
    """Máy chủ giả trên 127.0.0.1. `tra_loi(payload)` trả chữ, dict hoặc int (mã lỗi HTTP)."""

    def __init__(self):
        self.yeu_cau: list[dict] = []
        self.tra_loi = tra_loi_mau
        may = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                may.yeu_cau.append(payload)
                reply = may.tra_loi(payload)
                code, body = 200, None
                if isinstance(reply, int):
                    code, body = reply, {"error": "giả"}
                else:
                    if isinstance(reply, dict):
                        reply = json.dumps(reply, ensure_ascii=False)
                    body = {"choices": [{"message": {"content": reply}, "finish_reason": "stop"}]}
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def dong(self):
        self.server.shutdown()
        self.server.server_close()


@contextmanager
def may_chu_gia(monkeypatch, tmp_path):
    """Bật máy chủ giả và trỏ cấu hình AI vào nó; không đụng cài đặt thật."""
    from modules.ktnl import ai_assist

    may = MayChuGia()
    monkeypatch.setattr(ai_assist, "SETTINGS_PATH", str(Path(tmp_path) / "khong-co.json"))
    monkeypatch.setattr(ai_assist, "_sleep", lambda s: None)
    monkeypatch.setattr(ai_assist, "_NO_JSON_MODE", set())
    for name, value in (("PLT_KTNL_AI_URL", may.url), ("PLT_KTNL_AI_KEY", "khoa-gia"),
                        ("PLT_KTNL_AI_MODEL", "mo-hinh-gia"), ("NO_PROXY", "127.0.0.1"),
                        ("no_proxy", "127.0.0.1")):
        monkeypatch.setenv(name, value)
    try:
        yield may
    finally:
        may.dong()


def phan(payload) -> tuple[str, str, list]:
    """(chỉ dẫn, chữ người dùng đầu tiên, các phần ảnh)."""
    system, user = payload["messages"][0]["content"], payload["messages"][1]["content"]
    if isinstance(user, str):
        return system, user, []
    return system, user[0]["text"], [p for p in user[1:] if p["type"] == "image_url"]


def muc_trich(khoa, gia_tri: dict, nguon: str, trich_dan: str, **don_vi) -> dict:
    return {"khoa": khoa, "gia_tri": gia_tri, "dan_chung": [
        {"truong": k, "nguon": nguon, "trich_dan": trich_dan, "don_vi_goc": don_vi.get(k)}
        for k in gia_tri]}


def tra_loi_noi_dung(chi_dan: str, chu: str):
    """Câu trả lời đúng, chỉ phụ thuộc nội dung gói (dùng chung cho API và agent)."""
    if "Bạn trích dữ liệu" in chi_dan:
        out = []
        for code, line in re.findall(r"^\[(T\d+#[\w.\-]+)\] (.*)$", chu, re.M):
            m = re.match(r"Máy bơm (\w+) công suất (\d+) kW", line)
            if m and "Mỗi dòng của bảng thiết bị" in chi_dan:
                out.append(muc_trich("thiet_bi", {"ten": f"Máy bơm {m.group(1)}",
                                                  "p_dinh_muc_kw": int(m.group(2))}, code, line))
            m = re.match(r"Địa chỉ: (.+)$", line)
            if m and "Phân biệt cơ sở" in chi_dan:
                out.append(muc_trich("thong_tin_chung", {"dia_chi": m.group(1)}, code, line))
        return {"muc": out}
    if "Bạn xếp ảnh" in chi_dan:
        return {"anh": [{"ma": ma, "muc": "bom", "chu_thich": "Cụm bơm nước", "chu_trong_anh": [],
                         "tin_cay": 0.9, "dung": True, "ly_do": "thấy bơm"}
                        for ma in re.findall(r"^(T\d+) \| ", chu, re.M)]}
    return {"van_ban": (CAU_AN_TOAN * 8).strip()}


def tra_loi_mau(payload):
    chi_dan, chu, _anh = phan(payload)
    return tra_loi_noi_dung(chi_dan, chu)


def anh_van(path, seed: int, size=(320, 240), **kw):
    """Ảnh khối ngẫu nhiên có hạt giống, để không bị coi là gần trùng nhau."""
    import random

    rnd = random.Random(seed)
    small = Image.new("L", (9, 8))
    small.putdata([rnd.randrange(256) for _ in range(72)])
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    small.resize(size, Image.NEAREST).convert("RGB").save(str(path), **kw)


def du_an_ai(folder, dong: list[str] | None = None, so_anh: int = 0) -> str:
    """Dự án nhỏ: một tài liệu chữ và vài ảnh."""
    folder = str(folder)
    ho_so.tao(folder)
    dong = dong if dong is not None else [
        "Địa chỉ: Số 5 đường Ví dụ", "Máy bơm A công suất 15 kW", "Máy bơm B công suất 22 kW"]
    Path(folder, "nguon", "tai-lieu.txt").write_text("\n".join(dong), encoding="utf-8")
    for i in range(so_anh):
        anh_van(Path(folder, "anh", f"anh{i}.png"), i + 1)
    return folder


def ho_so_bo_luc(folder) -> dict:
    h = ho_so.doc(str(folder))
    for v in h["vet"].values():
        v.pop("luc", None)
    return h
