"""Ghép một file Word đủ 7 chương từ thư mục dự án."""
from __future__ import annotations

import dataclasses
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field

from modules.baocao_ktnl import (bieu_gia, can_bang, chuong, danh_so, dinh_muc, doi_chieu, ho_so, kew_chen,
                                 mau_cau, muc_su_dung, phap_ly, viec)
from modules.baocao_ktnl.dung import BaoCaoBuilder, DuyetChung, NguCanh, Thieu
from modules.ktnl import catalog, charts, remarks, review, word_post
from modules.ktnl.vnnum import is_num, norm_text, vn_num

_GOC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_LOC_DUOC = re.compile("|".join(["ông ty", "hà máy", "oanh nghiệp", "sản xuất",
                                 *(r"\s+".join(map(re.escape, t.split()))
                                   for t in mau_cau.TU_KHOA)]), re.I)
# đúng một từ chung thì vẫn lọc; giữ lại sẽ chặn luật lọc của câu sinh sẵn
_TU_CHUNG = {"công ty", "nhà máy", "doanh nghiệp", "sản xuất", "sản xuất kinh doanh",
             "hoạt động sản xuất", "hoạt động sản xuất kinh doanh", "kế hoạch sản xuất",
             "quá trình sản xuất", "dây chuyền sản xuất", "tình hình sản xuất"}
# cụm chung thêm sau: chỉ giữ khi cả chuỗi đúng bằng nó (LocTu.o_nguyen)
_TU_CHUNG_MOI = {t for t in mau_cau.TU_KHOA if t not in _TU_CHUNG}
# câu loader ghi khi dựng lại số liệu tháng từ sheet ba giá và bảng mức sử dụng
_DUNG_LAI = re.compile(r"(.*số liệu tháng của )(.*?)( được lấy từ sheet điện ba giá.*)", re.S)
_TOE_TINH = "TOE (tính từ hệ số quy đổi)"
_HOAN_VON = re.compile(r"Giải pháp (\d+): Thời gian hoàn vốn giản đơn trong Excel là ([\d.]+) "
                       r"tháng, tính lại được ([\d.]+) tháng\.")
_DOI_NAM = re.compile(r"Đã đổi thời gian hoàn vốn từ năm sang tháng ở giải pháp ([\d, ]+)\.")
_TOAN_CO_SO = re.compile(r"(?i)toàn (công ty|nhà máy)")
# Excel làm tròn 0,1 năm nên lệch tới 0,05 năm; cộng 0,01 vì câu cảnh báo in hai số lẻ
SAI_SO_NAM = 0.6 + 0.01


@dataclass
class KetQua:
    path: str
    canh_bao: list[str] = field(default_factory=list)
    thieu: list[Thieu] = field(default_factory=list)
    doi_chieu: list[dict] = field(default_factory=list)
    muc: list[dict] = field(default_factory=list)   # mục văn bản của bản nháp


@contextmanager
def _tai_goc():
    """Đường dẫn mẫu trong modules/ktnl tương đối so với gốc repo."""
    old = os.getcwd()
    os.chdir(_GOC)
    try:
        yield
    finally:
        os.chdir(old)


def xuat_bao_cao(thu_muc_du_an, out_path=None, *, cap_nhat_word: bool = True,
                 tien_trinh=None) -> KetQua:
    """
    Xuất báo cáo của một thư mục dự án.

    Raises:
        ho_so.HoSoError: Hồ sơ không hợp lệ hoặc không ghi được file đích.
    """
    folder = os.path.abspath(os.fspath(thu_muc_du_an))
    out = os.path.abspath(os.fspath(out_path)) if out_path else os.path.join(folder, "ra",
                                                                            "bao-cao-ktnl.docx")
    with _tai_goc():
        tmp = tempfile.mkdtemp(prefix="baocao_")
        try:
            return _xuat(folder, out, tmp, cap_nhat_word, tien_trinh)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def nhap_da_luu(thu_muc_du_an) -> tuple[KetQua, bool] | None:
    """(bản nháp đã lưu, còn đúng với hồ sơ hiện tại); chưa có thì None. Không dựng mới."""
    folder = os.path.abspath(os.fspath(thu_muc_du_an))
    saved = viec.doc_file(os.path.join(folder, "viec", "nhap.json"), {})
    try:
        kq = _tu_ban_luu(saved)
    except (KeyError, TypeError):
        return None
    try:
        con_dung = saved["khoa"] == _khoa_nhap(folder)
    except (ho_so.HoSoError, OSError):
        con_dung = False
    return kq, con_dung


def _tu_ban_luu(saved: dict) -> KetQua:
    return KetQua("", saved["canh_bao"], [Thieu(**t) for t in saved["thieu"]], [], saved["muc"])


def lap_nhap(thu_muc_du_an, tien_trinh=None) -> KetQua:
    """
    Bản nháp (mục văn bản, phần thiếu) mà không lưu Word; lưu lại ở viec/nhap.json.

    Raises:
        ho_so.HoSoError: Hồ sơ không hợp lệ.
    """
    folder = os.path.abspath(os.fspath(thu_muc_du_an))
    path = os.path.join(folder, "viec", "nhap.json")
    with _tai_goc():
        key = _khoa_nhap(folder)
        saved = viec.doc_file(path, {})
        if saved.get("khoa") == key:
            return _tu_ban_luu(saved)
        tmp = tempfile.mkdtemp(prefix="baocao_")
        try:
            kq = _xuat(folder, None, tmp, False, tien_trinh, chi_nhap=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        viec.ghi_file(path, {"khoa": key, "muc": kq.muc, "canh_bao": kq.canh_bao,
                             "thieu": [dataclasses.asdict(t) for t in kq.thieu]})
    return kq


def _khoa_nhap(folder: str) -> str:
    """Băm mọi thứ làm bản nháp đổi: hồ sơ (trừ chữ viết, vết), Excel, KEW, mã nguồn."""
    data = ho_so.doc(folder)
    parts: list = [{k: v for k, v in data.items() if k not in ("van_ban", "vet", "da_nap")}]
    # mục đã có chữ thì không còn báo thiếu: tính tên mục, không tính nội dung chữ
    parts.append(sorted(k for k, v in (data.get("van_ban") or {}).items() if str(v or "").strip()))
    tep = data.get("tep") or {}
    for key in ("dlnl", "gp", "kew", "kew_ket_qua"):
        if not tep.get(key):
            continue
        full = ho_so.duong_dan_trong(folder, tep[key])
        if key in ("dlnl", "gp"):
            if os.path.isfile(full):
                with open(full, "rb") as f:
                    parts.append(hashlib.sha256(f.read()).hexdigest())
            continue
        names = sorted(glob.glob(os.path.join(glob.escape(full), "*"))) if os.path.isdir(full) \
            else [full]
        parts.append([(os.path.basename(n), os.path.getsize(n), os.stat(n).st_mtime_ns)
                      for n in names if os.path.isfile(n)])
    if not (data.get("thong_tin_chung") or {}).get("ngay_bao_cao"):
        parts.append(datetime.date.today().isoformat())
    for name in sorted(glob.glob(os.path.join(glob.escape(os.path.dirname(
            os.path.abspath(__file__))), "*.py"))):
        with open(name, "rb") as f:
            parts.append(hashlib.sha256(f.read()).hexdigest())
    for name in (dinh_muc._PATH, phap_ly._PATH, bieu_gia._PATH):
        with open(name, "rb") as f:
            parts.append(hashlib.sha256(f.read()).hexdigest())
    text = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _xuat(folder, out, tmp, cap_nhat_word, tien_trinh, chi_nhap=False) -> KetQua:
    def step(pct, text):
        if tien_trinh:
            tien_trinh(pct, text)

    step(0, "Đọc hồ sơ")
    data, da_sua = ho_so.lam_sach(ho_so.doc(folder))
    errors = ho_so.kiem(data, None)
    if errors:
        raise ho_so.HoSoError("Hồ sơ có lỗi:\n" + "\n".join(errors))
    ng = NguCanh(thu_muc=folder, ho_so=data, nganh=data.get("nganh"),
                 ngay=phap_ly.ngay_ap_dung(data), tmp=tmp, tien_trinh=tien_trinh)
    ng.canh_bao.extend(f"{khoa}: đã đổi hoặc bỏ ký tự điều khiển không dùng được trong Word."
                       for khoa in da_sua)
    if ng.nganh is None:
        ng.them_thieu("nganh", "loại cơ sở (nha_may, benh_vien, toa_nha)", "toàn báo cáo")

    chua_ro = [v["so_hieu"] for v in phap_ly.chon(ng.ngay)
               if "chưa đối chiếu ngày hiệu lực" in (v.get("ghi_chu") or "")]
    if chua_ro:
        ng.canh_bao.append("Chưa đối chiếu ngày hiệu lực với văn bản gốc, cần soát trước khi "
                           f"phát hành: {', '.join(chua_ro)}.")

    step(10, "Đọc Excel")
    _nap_dlnl(ng)
    _nap_gp(ng)
    _ten_va_nam(ng)
    _tinh_dinh_muc(ng)
    _canh_bao_inps(ng)
    ng.canh_bao.extend(phap_ly.canh_bao_he_so(ng.ngay, ng.dlnl, ng.gp))

    step(25, "Lấy kết quả KEW")
    ng.kew = kew_chen.lay_ket_qua(ng)

    step(45, "Cân bằng điện năng")
    ng.can_bang = can_bang.tinh(data.get("thiet_bi") or [], ng.so_lieu.get("dien_kwh"))
    ng.canh_bao.extend(ng.can_bang.canh_bao)
    if ng.can_bang.khop is not None and ng.can_bang.khop < can_bang.NGUONG_KHOP \
            and ng.ngay.isoformat() < "2026-12-16":
        ng.canh_bao[-1] += " (áp dụng từ 16/12/2026)"

    step(55, "Dựng báo cáo")
    edits = {k: {"text": v} for k, v in (data.get("van_ban") or {}).items() if v and v.strip()}
    for k, edit in edits.items():
        if viec.la_may(data, f"van_ban.{k}"):
            edit["sig"] = data["vet"][f"van_ban.{k}"].get("sig", "")
    loc = mau_cau.LocTu(ng.nganh, _ten_rieng(ng), _chu_giu(ng), _o_nguyen(ng))
    rv = DuyetChung(edits, loc)
    b = BaoCaoBuilder(ng, rv, loc)
    with charts.text_filter(loc if ng.nganh in mau_cau.NGANH_DOI_TU else None):
        chuong.phan_dau(b, ng)
        for n, func in enumerate((chuong.chuong_1, chuong.chuong_2, chuong.chuong_3,
                                  chuong.chuong_4, chuong.chuong_5, chuong.chuong_6,
                                  chuong.chuong_7), 1):
            step(55 + n * 4, f"Chương {n}")
            func(b, ng)
        chuong.phu_luc(b, ng)
    b.end_landscape()
    rv.ket_thuc()
    ng.canh_bao.extend(rv.warnings)
    if ng.gp is not None:
        ng.canh_bao.extend(ng.gp.warnings)
    muc = [{"id": s.id, "tieu_de": s.title, "nhom": s.group, "chu": s.text, "facts": s.facts,
            "sig": s.sig, "giu_cho": not s.text or "[Cần bổ sung" in s.text}
           for s in rv.sections]
    if chi_nhap:
        return KetQua("", list(dict.fromkeys(ng.canh_bao)), ng.thieu, [], muc)

    step(88, "Đánh số và mục lục")
    ten = (data.get("thong_tin_chung") or {}).get("ten")
    danh_so.danh_so(b.doc)
    danh_so.dien_muc_luc(b.doc)
    danh_so.sua_id(b.doc)
    danh_so.dat_phan_trang(b.doc, "Báo cáo kiểm toán năng lượng"
                           + (f" - {norm_text(ten)}" if ten else ""))
    _luu(b, out)

    step(92, "Cập nhật trường")
    if cap_nhat_word:
        result = word_post.update_fields(out)
        if not result["ok"]:
            ng.canh_bao.append(result["message"])
            danh_so.bat_cap_nhat_khi_mo(out)
    else:
        danh_so.bat_cap_nhat_khi_mo(out)

    step(96, "Đối chiếu")
    checklist = doi_chieu.doi_chieu(ng, out)
    ng.canh_bao.extend(doi_chieu.kiem_so(ng, out))
    ng.canh_bao = list(dict.fromkeys(ng.canh_bao))
    doi_chieu.ghi_md(folder, checklist, ng.canh_bao, ng.thieu)
    step(100, "Xong")
    return KetQua(out, ng.canh_bao, ng.thieu, checklist, muc)


def _luu(b, out: str) -> None:
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(out), prefix=".bao-cao-", suffix=".docx")
    os.close(fd)
    try:
        b.save(tmp)
        os.replace(tmp, out)
    except PermissionError as exc:
        raise ho_so.HoSoError(f"Hãy đóng file {out} rồi chạy lại.") from exc
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _file_excel(ng, key: str, nhan: str) -> str | None:
    rel = (ng.ho_so.get("tep") or {}).get(key)
    if not rel:
        return None
    path = ho_so.duong_dan_trong(ng.thu_muc, rel)
    if not os.path.isfile(path):
        ng.canh_bao.append(f"Không tìm thấy file {nhan} '{rel}'; phần này để giữ chỗ.")
        return None
    if not path.lower().endswith((".xlsx", ".xlsm")):
        # Excel bị đổi đuôi (nhận theo nội dung): openpyxl chỉ mở theo đuôi .xlsx
        copy = os.path.join(ng.tmp, f"{key}.xlsx")
        shutil.copyfile(path, copy)
        return copy
    return path


def _nap_dlnl(ng) -> None:
    path = _file_excel(ng, "dlnl", "Excel DLNL")
    if not path:
        return
    from modules.ktnl.loader_dlnl import load_dlnl

    try:
        data = load_dlnl(path, strict=True)
    except Exception as exc:                # noqa: BLE001 - file hỏng không chặn báo cáo
        ng.canh_bao.append(f"Không đọc được file Excel DLNL: {exc}; phần này để giữ chỗ.")
        return
    _chuan_dien(data)
    # Excel không ghi đơn vị: khối dựng thêm lấy đơn vị theo ngành
    goc = data.product_unit
    data, canh_bao = muc_su_dung.bo_sung(dataclasses.replace(
        data, product_unit=muc_su_dung.don_vi_san_luong(data, ng.nganh)))
    data = dataclasses.replace(data, product_unit=goc)
    ng.dlnl = muc_su_dung.doi_nghin(data, ng.nganh)
    ng.canh_bao.extend(canh_bao)


def _tinh_dinh_muc(ng) -> None:
    nam, ky = dinh_muc.nam_so_lieu(ng.ho_so, ng.dlnl)
    ng.dinh_muc = dinh_muc.tinh(ng.ho_so.get("dinh_muc") or [], nam, ng.dlnl, ky)
    ng.canh_bao.extend(f"dinh_muc[{d.i}]: mã định mức '{d.ma}' không có trong danh mục."
                       for d in ng.dinh_muc
                       if d.ma and dinh_muc.tra(d.ma, None, None)["tinh_trang"] == "la")


def _canh_bao_inps(ng) -> None:
    """Nhắc mỗi lần xuất khi hồ sơ còn dùng số INPS thay số đọc từ ảnh, Excel."""
    so = (ng.ho_so.get("da_nap") or {}).get("kew_inps") or {}
    for row in ng.ho_so.get("thiet_bi") or []:
        if not isinstance(row, dict):
            continue
        rec = so.get(ho_so._chuan(row.get("ten")))
        if rec and is_num(row.get("p_do_kw")) and abs(row["p_do_kw"] - rec["inps"]) < 1e-6:
            ng.canh_bao.append(
                f"{row.get('ten')}: công suất đọc từ ảnh/Excel {vn_num(rec['anh'], 1)} kW, trung "
                f"bình INPS {vn_num(rec['inps'], 1)} kW; hồ sơ dùng INPS, hãy sửa ở bảng thiết bị "
                "KEW")


def _ten(name) -> str:
    return norm_text(name).lower()


def _chuan_dien(data) -> None:
    """Đưa chuỗi "Điện năng", "Điện lưới" của file về "Điện", không để điện bị tính hai lần."""
    from modules.ktnl import loader_dlnl

    khac = doi_chieu.TEN_DIEN[1:]
    cua_file = [s for s in data.fuels if _ten(s.name) in khac]
    if not cua_file:
        return
    dien = data.fuel("Điện")
    dung_lai = [(i, m) for i, m in enumerate(map(_DUNG_LAI.fullmatch, data.warnings)) if m]
    loader_dung = any(m.group(2).split(", ")[0] == "điện" for _i, m in dung_lai)
    if dien is not None and not loader_dung:
        data.warnings.append(
            f"Excel DLNL có cả dòng 'Điện' và '{cua_file[0].name}'; hai dòng không được gộp, "
            "hãy kiểm tra để điện không bị tính hai lần.")
        return
    toe_tinh = any(_TOE_TINH in m.group(2) for _i, m in dung_lai)
    if dien is not None:
        co_so_lieu = [s for s in cua_file if s.has_data()]
        if co_so_lieu:
            data.fuels.remove(dien)
            cua_file = co_so_lieu
            for i, m in dung_lai:
                items = [x for x in m.group(2).split(", ") if x != "điện"]
                data.warnings[i] = m.group(1) + ", ".join(items) + m.group(3) if items else ""
            data.warnings[:] = [w for w in data.warnings if w]
        else:
            # dòng của file để trống: giữ số cộng từ ba khung giờ
            for s in cua_file:
                data.fuels.remove(s)
            cua_file = []
    if len(cua_file) > 1:
        data.warnings.append("Excel DLNL có nhiều dòng điện ("
                             f"{', '.join(s.name for s in cua_file)}); các dòng không được gộp, "
                             "hãy kiểm tra để điện không bị tính hai lần.")
    chinh = _ten(cua_file[0].name) if cua_file else None

    for group in (data.fuels, data.costs, data.prices, data.totals, data.toe_split):
        found = sorted((s for s in group if _ten(s.name) in khac), key=lambda s: _ten(s.name) != chinh)
        if found and not any(_ten(s.name) == "điện" for s in group):
            found[0].name = "Điện"
    found = sorted((b for b in data.sec if _ten(b.fuel) in khac), key=lambda b: _ten(b.fuel) != chinh)
    if found and not any(_ten(b.fuel) == "điện" for b in data.sec):
        found[0].fuel = "Điện"
    for table in data.factors.values():
        for key in sorted(khac, key=lambda k: k != chinh):
            if key in table and "điện" not in table:
                table["điện"] = table.pop(key)

    if toe_tinh:
        toe = loader_dlnl._toe_from_fuels(data) or next(
            (b.energy for b in data.sec if b.fuel.strip().upper() == "TOE"), {})
        data.toe_month = dict(toe)
    _so_ba_gia(data)


def _so_ba_gia(data) -> None:
    """Loader chỉ so điện ba giá với chuỗi tên "Điện", nên so lại sau khi đổi tên."""
    from modules.ktnl import loader_dlnl

    dien = data.fuel("Điện")
    if dien is None:
        return
    for p in data.periods:
        vals = [v for m in p.months for t in loader_dlnl.TIERS
                if is_num(v := data.elec_tiers.get((p.label, m, t)))]
        tong = dien.year_sum(p)
        if vals and is_num(tong) and tong and abs(sum(vals) - tong) / abs(tong) > 0.005:
            text = (f"{p.short}: tổng điện ba giá ({vn_num(sum(vals), 0)} kWh) lệch quá 0,5% so "
                    f"với bảng tiêu thụ điện ({vn_num(tong, 0)} kWh).")
            if text not in data.warnings:
                data.warnings.append(text)


def _nap_gp(ng) -> None:
    path = _file_excel(ng, "gp", "Excel GP")
    if not path:
        return
    from modules.ktnl import gen_gp

    try:
        ng.gp, ng.gp_matches = gen_gp._prepare_gp(path, None, catalog.CATALOG_PATH, True)
    except Exception as exc:                # noqa: BLE001
        ng.canh_bao.append(f"Không đọc được file Excel GP: {exc}; phần này để giữ chỗ.")
        return
    ng.gp.warnings = _loc_hoan_von(ng.gp.warnings)


def _loc_hoan_von(warnings: list[str]) -> list[str]:
    """Bỏ cảnh báo hoàn vốn lệch do Excel làm tròn theo năm, gộp phần còn lại một dòng."""
    theo_nam = {n.strip() for w in warnings if (m := _DOI_NAM.fullmatch(w))
                for n in m.group(1).split(",")}
    out, lech = [], []
    for w in warnings:
        m = _HOAN_VON.fullmatch(w)
        if m is None:
            out.append(w)
            continue
        no, a, b = m.group(1), float(m.group(2)), float(m.group(3))
        if not (no in theo_nam and abs(a - b) <= SAI_SO_NAM):
            lech.append(f"giải pháp {no} (Excel {vn_num(a, 2)}, tính lại {vn_num(b, 2)})")
    if lech:
        out.append("Thời gian hoàn vốn giản đơn (tháng) trong Excel khác số tính lại: "
                   f"{'; '.join(lech)}.")
    return out


def _ten_va_nam(ng) -> None:
    """Tên cơ sở theo hồ sơ, kỳ cơ sở và các số chính lấy từ DLNL."""
    tt = ng.ho_so.get("thong_tin_chung") or {}
    ten = norm_text(tt.get("ten"))
    excel_names = {}
    for label, obj in (("DLNL", ng.dlnl), ("GP", ng.gp)):
        if obj is not None and obj.company:
            excel_names[label] = obj.company
            if ten and norm_text(obj.company).casefold() != ten.casefold():
                ng.canh_bao.append(f"Tên cơ sở trong Excel {label} ('{obj.company}') khác hồ sơ "
                                   f"('{ten}'); báo cáo dùng tên trong hồ sơ.")
    ng.so_lieu["ten_excel"] = excel_names
    if ten:
        if ng.dlnl is not None:
            ng.dlnl = dataclasses.replace(ng.dlnl, company=ten)
        if ng.gp is not None:
            ng.gp.company = ten

    found = re.search(r"(19|20)\d{2}", str(tt.get("nam_co_so") or ""))
    year = int(found.group(0)) if found else None
    period = None
    if ng.dlnl is not None:
        base = ng.dlnl.base_period
        period = next((p for p in ng.dlnl.periods
                       if p.year == year and not p.partial), None) or base
        if year and base is not None and base.year != year:
            ng.canh_bao.append(f"Năm cơ sở trong hồ sơ ({year}) khác kỳ cơ sở của Excel DLNL "
                               f"({base.year}); số liệu lấy theo "
                               f"{period.year if period else base.year}.")
    if ng.gp is not None and ng.gp.base_year and year and ng.gp.base_year != year:
        ng.canh_bao.append(f"Năm cơ sở trong hồ sơ ({year}) khác Excel GP ({ng.gp.base_year}).")
    ng.so_lieu["ky"] = period
    # nhãn phải đi cùng kỳ của số liệu; năm trong hồ sơ chỉ dùng khi không có DLNL
    if period is not None:
        label = f"kỳ {period.label}" if period.partial else f"năm {period.year}"
    else:
        label = f"năm {year}" if ng.dlnl is None and year else None
    ng.so_lieu["nam_co_so"] = label
    ng.so_lieu["tt_kiem_toan"] = ("Thông tư số 64/2026/TT-BCT" if ng.ngay.isoformat() >= "2026-11-20"
                                  else "Thông tư số 25/2020/TT-BCT")
    if period is None:
        return
    vals = [v for m in period.months if is_num(v := ng.dlnl.toe_month.get((period.label, m)))]
    ng.so_lieu["tong_toe"] = float(sum(vals)) if vals else None
    elec = next((s for s in map(ng.dlnl.fuel, doi_chieu.TEN_DIEN) if s is not None), None)
    if elec is None:
        ng.canh_bao.append("Không tìm thấy dòng điện (Điện, Điện năng, Điện lưới) trong Excel "
                           "DLNL; không lập được mức độ khớp cân bằng điện.")
    else:
        unit = norm_text(elec.unit if isinstance(elec.unit, str) else "").lower()
        factor = {"": 1, "kwh": 1, "mwh": 1000}.get(unit)
        total = elec.year_sum(period)
        if factor is None:
            ng.canh_bao.append(f"Đơn vị điện '{elec.unit}' trong Excel DLNL không phải kWh, MWh; "
                               "không dùng cho cân bằng.")
        elif is_num(total):
            ng.so_lieu["dien_kwh"] = float(total) * factor


def _ten_rieng(ng) -> list[str]:
    tt = ng.ho_so.get("thong_tin_chung") or {}
    tv = ng.ho_so.get("don_vi_tu_van") or {}
    names = [tt.get("ten"), tt.get("ten_ngan"), tt.get("dia_chi"), tv.get("ten"),
             tv.get("dia_chi")]
    names += list(ng.so_lieu.get("ten_excel", {}).values())
    return [str(n) for n in names if n]


def _chu_nguoi_dung(ng):
    """Mọi chuỗi người dùng nhập trong hồ sơ."""
    stack = [{k: v for k, v in ng.ho_so.items() if k not in ("vet", "da_nap")}]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
        elif isinstance(value, str):
            yield value


def _o_nguyen(ng) -> list[str]:
    """Ô người dùng nhập đúng một cụm chung: giữ cả ô, không chặn luật của câu khác."""
    return [v for v in _chu_nguoi_dung(ng) if norm_text(v).casefold() in _TU_CHUNG_MOI]


def _chu_excel(ng) -> list[str]:
    """Tên giải pháp, chữ trong bảng giải pháp và tên dòng số liệu lấy từ Excel."""
    out: list = []
    gp, dlnl = getattr(ng, "gp", None), getattr(ng, "dlnl", None)
    for s in getattr(gp, "solutions", None) or []:
        if getattr(s, "noi_vi_auto", False) or getattr(s, "library_only", False):
            continue
        # "Toàn Công ty" là chữ điền sẵn của mẫu Excel, vẫn đổi theo ngành
        out += [s.name, "" if _TOAN_CO_SO.fullmatch(norm_text(s.location)) else s.location]
        for block in s.blocks:
            out += [block.title, *block.header, *block.subheads]
            out += [c.value for row in block.rows for c in row.cells]
    for key in ("products", "materials", "fuels", "costs", "prices"):
        out += [x.name for x in getattr(dlnl, key, None) or []]
    # câu nhận xét viết thường chữ đầu của tên khi đứng giữa câu
    return [t for v in out if isinstance(v, str) for t in {v, remarks.lc(v)}]


def _chu_giu(ng) -> list[str]:
    """Chữ người dùng tự viết (hồ sơ, bản chữ thay thế) không qua lọc từ."""
    out: list[str] = []

    def walk(value):
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str) and _LOC_DUOC.search(value):
            # thêm từng dòng vì báo cáo in mỗi dòng, mỗi đoạn riêng
            lines = [line.strip() for line in value.splitlines()]
            for text in {value, norm_text(value), *lines,
                         *(line[2:] for line in lines if line.startswith("- "))}:
                chung = norm_text(text).casefold()
                if _LOC_DUOC.search(text) and chung not in _TU_CHUNG | _TU_CHUNG_MOI:
                    out.append(text)

    walk({k: v for k, v in ng.ho_so.items() if k not in ("vet", "da_nap")})
    for text in (ng.ho_so.get("van_ban") or {}).values():
        for block in review.text_to_blocks(text or "")[0]:
            walk([block.get("text"), block.get("items")])
    walk(_chu_excel(ng))
    return out
