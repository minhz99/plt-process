"""Việc dài chạy nền: một việc mỗi dự án, có tiến độ, dừng được, trạng thái lưu trên đĩa."""
from __future__ import annotations

import contextlib
import copy
import dataclasses
import logging
import os
import secrets
import threading
import time

from modules.baocao_ktnl import bieu_mau, ho_so, kho, viec

LOAI = ("quet", "doc", "nhap", "viet", "xuat")
_log = logging.getLogger(__name__)
KHOA = threading.Lock()         # giữ khi đăng ký việc hoặc khi xoá, để hai việc đó không chen nhau
# lap_nhap, xuat_bao_cao, lay_kew đổi thư mục làm việc hoặc stdout của cả tiến trình
_NANG = threading.Lock()
_viec: dict[str, dict] = {}     # thư mục dự án -> việc gần nhất
_HAN_TAM = 24 * 3600


class DungViec(Exception):
    """Người dùng bấm dừng."""


def _file(folder: str) -> str:
    return viec.duong(folder, "viec", "cong-viec.json")


def _dang_giu(folder: str) -> dict | None:
    cv = _viec.get(folder)
    return cv if cv and cv["trang_thai"] == "dang_chay" else None


def dang_chay(folder: str, *loai: str) -> bool:
    cv = _dang_giu(folder)
    return bool(cv) and (not loai or cv["loai"] in loai)


def cam_khi_chay(folder: str, *loai: str) -> None:
    if dang_chay(folder, *loai):
        raise kho.LoiApi("dang_chay", "Dự án đang chạy một việc khác, hãy đợi xong hoặc bấm Dừng.",
                         409, viec=lay(folder))


def _cong_khai(cv: dict) -> dict:
    return {k: copy.deepcopy(v) for k, v in cv.items() if not k.startswith("_")}


def lay(folder: str) -> dict | None:
    cv = _viec.get(folder)
    if cv:
        return _cong_khai(cv)
    saved = viec.doc_file(_file(folder), {})
    if not saved:
        return None
    if saved.get("trang_thai") == "dang_chay":      # server tắt giữa chừng
        saved["trang_thai"] = "gian_doan"
        saved["dang_dung"] = False
    return saved


def dung(folder: str) -> dict:
    cv = _dang_giu(folder)
    if not cv:
        raise kho.LoiApi("khong_chay", "Không có việc nào đang chạy.", 409)
    cv["_dung"].set()
    cv["dang_dung"] = True
    return _cong_khai(cv)


def _luu(folder: str, cv: dict) -> None:
    try:
        viec.ghi_file(_file(folder), _cong_khai(cv))
    except OSError as exc:
        _log.warning("Không ghi được trạng thái việc: %s", type(exc).__name__)


class _Chay:
    """Ngữ cảnh của một việc đang chạy."""

    def __init__(self, folder: str, cv: dict):
        self.folder, self.cv = folder, cv

    def kiem_dung(self) -> None:
        if self.cv["_dung"].is_set():
            raise DungViec()

    def tien(self, pct: float, buoc: str) -> None:
        self.cv["phan_tram"] = max(self.cv["phan_tram"], min(99, int(pct)))
        self.cv["buoc"] = buoc

    def giai_doan(self, pct: int, buoc: str) -> None:
        self.kiem_dung()
        self.tien(pct, buoc)
        _luu(self.folder, self.cv)

    def them(self, muc: str, dong) -> None:
        ds = self.cv["ket_qua"][muc]
        for text in dong:
            text = kho.sach_loi(text, self.folder)
            if text not in ds:
                ds.append(text)

    @contextlib.contextmanager
    def khoa_nang(self):
        while not _NANG.acquire(timeout=0.5):
            self.kiem_dung()
            self.cv["buoc"] = "Đang chờ dự án khác chạy xong"
        try:
            self.kiem_dung()
            yield
        finally:
            _NANG.release()

    def bao(self, lo: int, hi: int, ten: str):
        """Callback `tien_trinh` của ghép báo cáo."""
        def cb(pct, text):
            if pct <= 88:       # sau mốc này Word đã hoặc sắp được thay: để chạy cho xong
                self.kiem_dung()
            self.tien(lo + (hi - lo) * pct / 100, f"{ten}: {text}")
        return cb


# ── các bước ──

def _quet(cx: _Chay, hi: int) -> None:
    from modules.baocao_ktnl import nguon, trich_xuat

    folder = cx.folder
    cx.giai_doan(0, "Chuẩn bị file đo")

    def nen(pct, text):
        cx.kiem_dung()
        cx.tien(hi * 0.3 * pct / 100, text)

    nguon.nen_thu_muc_kew(folder, nen)
    cx.giai_doan(int(hi * 0.3), "Quét và phân loại file")
    disk = kho.file_tren_dia(folder)
    kq = nguon.quet(folder)
    kho.ghi_da_quet(folder, disk)
    cx.giai_doan(int(hi * 0.9), "Gỡ giá trị không còn trong tài liệu")
    da_go = trich_xuat.don_nguon(folder)
    cx.them("tom_tat", [f"Đã quét {len(kq.tep)} file"])
    cx.them("canh_bao", kq.canh_bao)
    cx.them("canh_bao", [f"{m['khoa']}: {m['ly_do']}" for m in da_go])
    cx.cv["ket_qua"]["bo_qua"] = [{"duong_dan": b["duong_dan"],
                                   "ly_do": kho.sach_loi(b["ly_do"], folder)} for b in kq.bo_qua]


def _goi_ai(cx: _Chay, goi: list, lo: int, hi: int, ten: str) -> bool:
    """Gửi các gói; trả True nếu dịch vụ lỗi tới mức phải dừng."""
    dem = [0]

    def cb(pct, _ma):
        cx.kiem_dung()
        dem[0] += 1
        cx.tien(lo + (hi - lo) * pct / 100, f"{ten}: gói {dem[0]}/{len(goi)}")

    kq = viec.chay_api(cx.folder, goi, cb)
    cx.them("tom_tat", [f"{ten}: xong {len(kq['xong'])}/{len(goi)} gói"])
    cx.them("loi_goi", ["; ".join(e["loi"]) for e in kq["loi"]])
    if kq["dung_som"]:
        cx.them("canh_bao", ["Đã dừng sớm do dịch vụ AI lỗi; phần đã xong được giữ."])
    return kq["dung_som"]


def _kiem_may_chu(may_chu) -> None:
    from modules.ktnl import ai_assist

    if not ai_assist.enabled():
        raise kho.LoiApi("chua_co_khoa", "Chưa cài khoá AI.", 503)
    if may_chu != ai_assist.host():
        raise kho.LoiApi("may_chu_doi", "Dịch vụ AI đã đổi, hãy xem lại nơi nhận dữ liệu rồi "
                         "bấm lại.", 409, may_chu=ai_assist.host())


def _lam_quet(cx, _opt):
    _quet(cx, 100)


def _lam_doc(cx, opt):
    from modules.baocao_ktnl import anh, trich_xuat

    _quet(cx, 30)
    cx.giai_doan(30, "Đọc bảng đo KEW")
    with cx.khoa_nang():
        cx.giai_doan(32, "Đọc bảng đo KEW")
        kew = trich_xuat.lay_kew(cx.folder)
    cx.them("canh_bao", kew.canh_bao)
    viec.ghi_file(viec.duong(cx.folder, "viec", "da-doc.json"), {"da_doc": True})
    if kew.ghi:
        cx.them("tom_tat", [f"Bảng KEW: ghi {len(kew.ghi)} trường"])
    if not opt["ai"]:
        cx.giai_doan(70, "Xếp ảnh theo tên file")
        kq = anh.xep_theo_ten(cx.folder)
        cx.them("tom_tat", [f"Xếp ảnh theo tên file: đặt {len(kq.ghi)} ảnh"])
        return
    _kiem_may_chu(opt["may_chu"])
    cx.giai_doan(45, "Đọc tài liệu")
    if _goi_ai(cx, viec.goi_viec(cx.folder, "trich"), 45, 80, "Đọc tài liệu"):
        return
    _kiem_may_chu(opt["may_chu"])
    cx.giai_doan(80, "Xếp ảnh")
    _goi_ai(cx, viec.goi_viec(cx.folder, "anh"), 80, 100, "Xếp ảnh")


def _lam_nhap(cx, _opt):
    from modules.baocao_ktnl import ghep

    with cx.khoa_nang():
        cx.giai_doan(0, "Cập nhật nội dung")
        kq = ghep.lap_nhap(cx.folder, cx.bao(0, 100, "Cập nhật nội dung"))
    cx.them("canh_bao", kq.canh_bao)
    cx.them("tom_tat", [f"Đã dựng {len(kq.muc)} mục văn bản"])


def _lam_viet(cx, opt):
    from modules.baocao_ktnl import ghep, viet

    with cx.khoa_nang():
        cx.giai_doan(0, "Cập nhật nội dung")
        ghep.lap_nhap(cx.folder, cx.bao(0, 30, "Cập nhật nội dung"))
        chon = opt["muc"]
        goi = viet.goi_viet(cx.folder, tat_ca=chon is not None)
    if chon is not None:
        goi = [g for g in goi if g.rieng["id"] in chon]
    _kiem_may_chu(opt["may_chu"])
    if not goi:
        cx.them("tom_tat", ["Không có mục nào cần viết"])
        return
    cx.giai_doan(30, "Viết nội dung")
    _goi_ai(cx, goi, 30, 100, "Viết nội dung")


def _lam_xuat(cx, _opt):
    from modules.baocao_ktnl import can_bang, ghep

    with cx.khoa_nang():
        cx.giai_doan(0, "Tạo báo cáo")
        ban = kho.phien_ban(cx.folder)
        try:
            kq = ghep.xuat_bao_cao(cx.folder, tien_trinh=cx.bao(0, 100, "Tạo báo cáo"))
        except PermissionError as exc:
            raise ho_so.HoSoError("Hãy đóng file Word, Excel đang mở rồi chạy lại.") from exc
    sach = lambda text: kho.sach_loi(text, cx.folder)       # noqa: E731
    canh_bao = [sach(c) for c in kq.canh_bao]
    khac, gop = can_bang.gop_thieu(kq.thieu)
    viec.ghi_file(viec.duong(cx.folder, "viec", "ket-qua.json"), {
        "luc": viec.bay_gio(), "phien_ban": ban, "canh_bao": canh_bao,
        "thieu": [{**dataclasses.asdict(t), "toi": bieu_mau.toi(t.khoa)} for t in khac],
        "thieu_gop": gop,
        "doi_chieu": [{k: (sach(v) if isinstance(v, str) else v) for k, v in row.items()}
                      for row in kq.doi_chieu]})
    cx.them("canh_bao", canh_bao)
    cx.them("tom_tat", ["Đã tạo báo cáo Word"])


_BUOC = {"quet": _lam_quet, "doc": _lam_doc, "nhap": _lam_nhap, "viet": _lam_viet,
         "xuat": _lam_xuat}


def _don_tam(folder: str) -> None:
    tam = viec.duong(folder, "viec", "tam")
    with contextlib.suppress(OSError):
        for name in os.listdir(tam):
            path = os.path.join(tam, name)
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(path) > _HAN_TAM:
                    os.unlink(path)


def _chay(folder: str, cv: dict, opt: dict) -> None:
    from modules import archive
    from modules.ktnl import ai_assist

    cx = _Chay(folder, cv)
    trang_thai, loi = "loi", "Có lỗi không lường trước khi chạy, xem cửa sổ server."
    try:
        _don_tam(folder)
        _BUOC[cv["loai"]](cx, opt)
        trang_thai, loi = "xong", None
    except DungViec:
        trang_thai, loi = "da_dung", None
    except kho.LoiApi as exc:
        loi = exc.thong_bao
    except (ho_so.HoSoError, archive.ArchiveError, ai_assist.AiError) as exc:
        loi = kho.sach_loi(exc, folder)
    except Exception:                       # noqa: BLE001 - không gửi nội dung ngoại lệ ra ngoài
        _log.exception("Việc '%s' lỗi", cv["loai"])
    finally:
        cuoi = {"loi": loi, "dang_dung": False, "ket_thuc": viec.bay_gio()}
        if trang_thai == "xong":
            cuoi.update(phan_tram=100, buoc="Xong")
        cuoi["trang_thai"] = trang_thai
        # Ghi đĩa xong mới công bố: client thấy "xong" là có thể xoá (đổi tên) dự án ngay,
        # trên Windows sẽ lỗi nếu cong-viec.json còn đang mở.
        try:
            _luu(folder, {**cv, **cuoi})
        finally:
            cv.update(cuoi)


def bat_dau(folder: str, loai, ai: bool = False, may_chu=None, muc=None) -> dict:
    if loai not in LOAI:
        raise kho.sai("Loại việc không hợp lệ.")
    if muc is not None and not (isinstance(muc, list) and all(isinstance(m, str) for m in muc)):
        raise kho.sai("Danh sách mục không hợp lệ.")
    if loai == "viet" or (loai == "doc" and ai):
        _kiem_may_chu(may_chu)
    cv = {"id": secrets.token_hex(4), "loai": loai, "trang_thai": "dang_chay", "phan_tram": 0,
          "buoc": "Đang bắt đầu", "dang_dung": False, "bat_dau": viec.bay_gio(),
          "ket_thuc": None, "loi": None,
          "ket_qua": {"tom_tat": [], "canh_bao": [], "loi_goi": [], "bo_qua": []},
          "_dung": threading.Event()}
    with KHOA:
        cam_khi_chay(folder)
        if not os.path.isfile(os.path.join(folder, ho_so.TEN_FILE)):
            raise kho.khong_co("Không có dự án này.")
        _viec[folder] = cv
        _luu(folder, cv)
    out = _cong_khai(cv)
    opt = {"ai": bool(ai), "may_chu": may_chu, "muc": muc}
    threading.Thread(target=_chay, args=(folder, cv, opt), daemon=True).start()
    return out


def quen(folder: str) -> None:
    _viec.pop(folder, None)
