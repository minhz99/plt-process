"""
Gói việc AI: khung dữ liệu, đọc kết quả, vết, khoá ghi, trạng thái, gọi API, xuất và nộp.

API và AI agent dùng chung hàm dựng gói (`goi_viec`) và hàm kiểm, ghi (`ap_dung`).
"""
from __future__ import annotations

import base64
import contextlib
import datetime
import hashlib
import importlib
import json
import os
import random
import re
import threading
import time
import uuid
from dataclasses import dataclass, field

from modules.baocao_ktnl import ho_so
from modules.ktnl.vnnum import slug

PHIEN_BAN_GOI = 1
LOAI = ("trich", "anh", "viet")
CAU_HINH = {"ky_tu_goi": (40000, 5000, 200000), "anh_lo": (8, 1, 20),
            "anh_canh": (1024, 256, 2048), "anh_moi_cho": (4, 1, 20)}
_MODULE = {"trich": "trich_xuat", "anh": "anh", "viet": "viet"}
CHO_KHOA = 60
KHOA_CU = 120
CHO_XOA_KHOA = 10


@dataclass
class GoiViec:
    ma: str
    loai: str
    nhom: str
    chi_dan: str
    du_lieu: str
    khuon: dict
    anh: list = field(default_factory=list)     # [{"ma", "file" (tương đối), "bam"}]
    rieng: dict = field(default_factory=dict)   # chỉ dùng trong bộ nhớ, không xuất


@dataclass
class ApDung:
    ghi: list = field(default_factory=list)         # khoá đã ghi
    can_xem: list = field(default_factory=list)     # mục cần người xem
    canh_bao: list = field(default_factory=list)
    nhan: int = 0           # số mục nhận
    bo: int = 0             # số mục bị bỏ
    bo_truong: int = 0      # số trường bị bỏ trong mục được nhận


class KetQuaSai(ValueError):
    """Câu trả lời không dùng được; `loi` để người làm sửa."""

    def __init__(self, loi):
        self.loi = [loi] if isinstance(loi, str) else list(loi)
        super().__init__("; ".join(self.loi))


def tao_goi(loai: str, nhom: str, chi_dan: str, du_lieu: str, khuon: dict, anh: list | None = None,
            rieng: dict | None = None) -> GoiViec:
    anh = anh or []
    base = json.dumps([PHIEN_BAN_GOI, chi_dan, du_lieu, khuon, [[a["ma"], a["bam"]] for a in anh]],
                      ensure_ascii=False, sort_keys=True)
    ten = re.sub(r"[^a-z0-9-]+", "-", slug(nhom).encode("ascii", "ignore").decode()).strip("-")
    ma = f"{loai}-{ten}-{hashlib.sha256(base.encode('utf-8', 'replace')).hexdigest()[:10]}"
    return GoiViec(ma, loai, nhom, chi_dan, du_lieu, khuon, anh, rieng or {})


def khung(the: str, noi_dung: str, **thuoc_tinh) -> str:
    """Đóng khung dữ liệu trong thẻ; dữ liệu không thể đóng thẻ."""
    def sach(text) -> str:
        return str(text).replace("<", "‹").replace(">", "›")

    attrs = "".join(' {}="{}"'.format(k, " ".join(sach(v).replace('"', "").split()))
                    for k, v in thuoc_tinh.items())
    return f"<{the}{attrs}>\n{sach(noi_dung)}\n</{the}>"


def _tu_choi(value):
    raise ValueError(f"không nhận {value}")


def doc_json(text: str) -> dict:
    """Một đối tượng JSON trong câu trả lời, có thể bọc ```json."""
    s = str(text or "").strip().lstrip("\ufeff")
    fence = re.match(r"^```[A-Za-z]*\s*(.*?)\s*```$", s, re.S)
    if fence:
        s = fence.group(1)
    data = None
    for candidate in (s, s[s.find("{"):s.rfind("}") + 1]):
        try:
            data = json.loads(candidate, parse_constant=_tu_choi)
            break
        except (ValueError, RecursionError):
            continue
    if not isinstance(data, dict):
        raise KetQuaSai("Kết quả phải là một đối tượng JSON hợp lệ (không dùng NaN, Infinity).")
    return data


# ── cấu hình, tệp phụ ──

def duong(thu_muc: str, *parts: str) -> str:
    return os.path.join(thu_muc, *parts)


def doc_file(path: str, mac_dinh):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return mac_dinh
    return data if isinstance(data, type(mac_dinh)) else mac_dinh


def ghi_file(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ho_so.ghi_json(path, data)


def cau_hinh(thu_muc: str, **doi) -> dict:
    """Cấu hình đang dùng; giá trị truyền vào được lưu lại để `viec` và `nop` ra cùng mã gói."""
    path = duong(thu_muc, "viec", "cau-hinh.json")
    saved = doc_file(path, {})
    moi = {k: v for k, v in doi.items() if v is not None}
    saved.update(moi)
    out = {}
    for key, (mac_dinh, thap, cao) in CAU_HINH.items():
        value = saved.get(key, mac_dinh)
        if not isinstance(value, int) or isinstance(value, bool) or not thap <= value <= cao:
            raise ho_so.HoSoError(f"Tuỳ chọn {key} phải là số nguyên từ {thap} đến {cao}.")
        out[key] = value
    if moi:
        ghi_file(path, saved)
    return out


def bay_gio() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


# ── vết ──

_KHOA_HANG = re.compile(r"^(\w+)\[(\d+)\](?:\.(\w+))?$")


def lay_gia_tri(h: dict, khoa: str):
    """Giá trị tại một khoá vết; None nếu không còn."""
    if khoa.startswith("anh[") and khoa.endswith("]"):
        rel = khoa[4:-1]
        return next((a for a in h.get("anh") or []
                     if isinstance(a, dict) and a.get("file") == rel), None)
    if khoa.startswith("van_ban."):
        return (h.get("van_ban") or {}).get(khoa[len("van_ban."):])
    m = _KHOA_HANG.match(khoa)
    if m:
        rows = h.get(m.group(1))
        i = int(m.group(2))
        if not isinstance(rows, list) or i >= len(rows):
            return None
        if not m.group(3):
            return rows[i]
        return rows[i].get(m.group(3)) if isinstance(rows[i], dict) else None
    head, _, tail = khoa.partition(".")
    value = h.get(head)
    if not tail:
        return value
    return value.get(tail) if isinstance(value, dict) else None


def bam_gia_tri(value) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def dinh_danh_hang(h: dict, khoa: str) -> list | None:
    """Định danh (trường định danh và khu_vuc) của hàng chứa một ô."""
    m = _KHOA_HANG.match(khoa)
    if not m or not m.group(3):
        return None
    row = lay_gia_tri(h, f"{m.group(1)}[{m.group(2)}]")
    if not isinstance(row, dict):
        return None
    keys = dict.fromkeys((*ho_so._KHOA_DINH_DANH.get(m.group(1), ("ten",)), "khu_vuc"))
    return [ho_so._chuan(row.get(k)) for k in keys]


def _dung_hang(h: dict, khoa: str, entry: dict) -> bool:
    """
    Vết vẫn trỏ đúng hàng đã ghi; vết không có định danh (cũ, hoặc rỗng) thì coi là đúng.

    Khu vực điền thêm sau (trước đó trống) vẫn là cùng hàng.
    """
    cu = entry.get("hang")
    if not cu or not any(cu):
        return True
    moi = dinh_danh_hang(h, khoa)
    return cu == moi or (moi is not None and len(cu) > 1 and len(cu) == len(moi)
                         and not cu[-1] and cu[:-1] == moi[:-1])


@contextlib.contextmanager
def sua_hang(h: dict, ds: str, i: int):
    """Máy đổi định danh của hàng thì các vết đang đúng của hàng đó đi theo."""
    prefix = f"{ds}[{i}]."
    giu = [k for k, e in (h.get("vet") or {}).items()
           if k.startswith(prefix) and isinstance(e, dict) and _dung_hang(h, k, e)]
    yield
    for khoa in giu:
        entry = h["vet"].get(khoa)
        if entry and "hang" in entry:
            entry["hang"] = dinh_danh_hang(h, khoa)


def ghi_vet(h: dict, khoa: str, cach: str, nguon: str, trich_dan: str = "",
            sig: str | None = None) -> None:
    entry = {"nguon": nguon, "trich_dan": trich_dan, "cach": cach, "luc": bay_gio(),
             "bam": bam_gia_tri(lay_gia_tri(h, khoa))}
    hang = dinh_danh_hang(h, khoa)
    if hang is not None:
        entry["hang"] = hang
    if sig is not None:
        entry["sig"] = sig
    h.setdefault("vet", {})[khoa] = entry


def la_may(h: dict, khoa: str) -> bool:
    """Giá trị hiện tại do máy ghi và chưa ai sửa."""
    vet = (h.get("vet") or {}).get(khoa)
    value = lay_gia_tri(h, khoa)
    return (isinstance(vet, dict) and vet.get("cach") in ("ai", "cong_cu") and value is not None
            and vet.get("bam") == bam_gia_tri(value) and _dung_hang(h, khoa, vet))


def cap_nhat_vet(h: dict) -> None:
    """Giá trị người đã sửa thì chuyển thành của người hoặc bỏ vết."""
    vet = h.get("vet")
    if not isinstance(vet, dict):
        h["vet"] = {}
        return
    for khoa in list(vet):
        entry, value = vet[khoa], lay_gia_tri(h, khoa)
        if isinstance(entry, dict) and value is not None and entry.get("bam") == bam_gia_tri(value) \
                and _dung_hang(h, khoa, entry):
            continue
        if isinstance(entry, dict) and khoa.startswith("anh[") and value is None:
            continue                    # người đã bỏ ảnh
        if (isinstance(entry, dict) and khoa.startswith(("van_ban.", "anh["))
                and value not in (None, "")):
            entry["cach"] = "nguoi"
            entry["bam"] = bam_gia_tri(value)
            continue
        del vet[khoa]


def xoa_hang(h: dict, ds: str, i: int) -> None:
    """Xoá một hàng và đánh lại chỉ số trong vết."""
    del h[ds][i]
    moi = {}
    for khoa, entry in (h.get("vet") or {}).items():
        m = _KHOA_HANG.match(khoa)
        if m and m.group(1) == ds:
            j = int(m.group(2))
            if j == i:
                continue
            if j > i:
                khoa = f"{ds}[{j - 1}]" + (f".{m.group(3)}" if m.group(3) else "")
        moi[khoa] = entry
    h["vet"] = moi


# ── khoá ghi, trạng thái ──

def _ma_khoa(path: str) -> str:
    with open(path, encoding="ascii", errors="replace") as f:
        return f.read(100)


def _khoa_bo_lai(path: str) -> bool:
    """Chỉ stat: trên Windows, mở file khoá để đọc sẽ cản người giữ xoá nó."""
    return time.time() - os.path.getmtime(path) > KHOA_CU


def _xoa_khoa(path: str, ma: str) -> None:
    """Nhả khoá của mình; khoá của người khác thì không xoá."""
    han = time.monotonic() + CHO_XOA_KHOA
    while True:
        try:
            if _ma_khoa(path) == ma:
                os.unlink(path)
            return
        except FileNotFoundError:
            return
        except PermissionError:             # Windows: tiến trình khác đang mở khoá
            if time.monotonic() > han:
                return
            time.sleep(random.uniform(0.01, 0.05))
        except OSError:
            return


def _giu_khoa(path: str, ma: str, xong: threading.Event) -> None:
    """Làm mới mtime khi việc dài, để khoá còn sống không bị coi là bỏ lại."""
    while not xong.wait(KHOA_CU / 4):
        with contextlib.suppress(OSError):
            if _ma_khoa(path) == ma:
                os.utime(path)


@contextlib.contextmanager
def khoa_ghi(thu_muc: str):
    """Khoá giữa các tiến trình bằng file tạo O_EXCL; không giữ khi đang gọi AI."""
    path = duong(thu_muc, "viec", ".khoa")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    han = time.monotonic() + CHO_KHOA
    ma = uuid.uuid4().hex
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, ma.encode("ascii"))
            finally:
                os.close(fd)
            break
        except (FileExistsError, PermissionError):
            with contextlib.suppress(OSError):
                if _khoa_bo_lai(path):
                    cu = _ma_khoa(path)
                    if _khoa_bo_lai(path) and _ma_khoa(path) == cu:
                        os.unlink(path)
                        continue
            if time.monotonic() > han:
                raise ho_so.HoSoError("Thư mục dự án đang được tiến trình khác ghi, hãy thử lại.")
            time.sleep(0.05)
    xong = threading.Event()
    giu = threading.Thread(target=_giu_khoa, args=(path, ma, xong), daemon=True)
    try:
        giu.start()
        yield
    finally:
        xong.set()
        giu.join()
        _xoa_khoa(path, ma)


def trang_thai(thu_muc: str) -> dict:
    return doc_file(duong(thu_muc, "viec", "trang-thai.json"), {})


def _dat_trang_thai(thu_muc: str, goi: GoiViec, xong: bool, loi: list | None = None) -> None:
    data = trang_thai(thu_muc)
    data[goi.ma] = {"xong": xong, "loi": loi or [], "loai": goi.loai, "luc": bay_gio()}
    ghi_file(duong(thu_muc, "viec", "trang-thai.json"), data)


def can_xem(thu_muc: str) -> dict:
    return doc_file(duong(thu_muc, "trich", "can-xem.json"), {})


def dat_can_xem(thu_muc: str, ma: str, muc: list) -> None:
    """Gọi khi đang giữ khoá ghi."""
    data = can_xem(thu_muc)
    if muc:
        data[ma] = muc
    elif ma not in data:
        return
    else:
        del data[ma]
    ghi_file(duong(thu_muc, "trich", "can-xem.json"), data)


# ── cần xem ──

class KhongCoMuc(LookupError):
    """Mục cần xem không còn."""


class KhongNhanDuoc(ValueError):
    """Mục chỉ bỏ được, hoặc ô đã đổi."""


def can_xem_con_lai(thu_muc: str) -> list[dict]:
    """Mục cần người xem chưa quyết, kèm `id` và `ma_goi`. Không dựng lại gói (chậm)."""
    data = can_xem(thu_muc)
    hien_hanh = set(trang_thai(thu_muc)) | {"go-cu", "kew"}
    da_quyet = doc_file(duong(thu_muc, "trich", "da-quyet.json"), {})
    out: dict = {}
    for ma, muc in data.items():
        if ma not in hien_hanh:
            continue
        for m in muc:
            id_muc = bam_gia_tri([ma, m])
            if id_muc not in da_quyet:
                out[id_muc] = {**m, "id": id_muc, "ma_goi": ma}
    return list(out.values())


def _trong(value):
    return None if value in (None, "", []) else value


def nhan_duoc(h: dict, muc: dict) -> bool:
    """Khoá chỉ đúng một ô có trong lược đồ, giá trị hợp lệ và ô chưa đổi."""
    khoa, value = muc.get("khoa"), muc.get("gia_tri")
    if not isinstance(khoa, str) or _trong(value) is None:
        return False
    if isinstance(value, str) and ho_so._XML_CAM.search(value):
        return False
    m = _KHOA_HANG.match(khoa)
    dau, cham, duoi = khoa.partition(".")
    if m:
        ds, i, truong = m.group(1), int(m.group(2)), m.group(3)
        kind = (ho_so._DANH_SACH.get(ds) or {}).get(truong) if ds != "anh" else None
        rows = h.get(ds)
        if kind is None or not isinstance(rows, list) or i >= len(rows):
            return False
    elif khoa == "nganh":
        kind = "s" if value in ho_so.NGANH else None
    elif khoa == "nganh_nghe":
        kind = "s"
    elif dau == "van_ban" and cham:
        from modules.baocao_ktnl.mau_cau import MUC

        kind = "s" if duoi in MUC else None
    elif dau != "tep" and cham:
        kind = (ho_so._DOI_TUONG.get(dau) or {}).get(duoi)
    else:
        return False
    if kind is None or ho_so._loi_gia_tri(value, kind):
        return False
    hien_tai = _trong(lay_gia_tri(h, khoa))
    return hien_tai == _trong(muc.get("cu")) or hien_tai == value


def quyet_can_xem(thu_muc: str, id_muc: str, nhan: bool) -> dict:
    """
    Nhận (ghi giá trị như người sửa) hoặc bỏ một mục cần xem; lần sau không hiện lại.

    Raises:
        KhongCoMuc: không còn mục này.
        KhongNhanDuoc: không nhận được hoặc ô đã đổi.
    """
    with khoa_ghi(thu_muc):
        muc = next((m for m in can_xem_con_lai(thu_muc) if m["id"] == id_muc), None)
        if muc is None:
            raise KhongCoMuc(id_muc)
        khoa = muc.get("khoa")
        if nhan:
            h = ho_so.doc(thu_muc)
            cap_nhat_vet(h)
            if not nhan_duoc(h, muc):
                raise KhongNhanDuoc(khoa)
            _dat_o(h, khoa, muc["gia_tri"])
            ghi_vet(h, khoa, "nguoi", muc.get("nguon") or "", muc.get("trich_dan") or "")
            cap_nhat_vet(h)
            ho_so.ghi(thu_muc, h)
        path = duong(thu_muc, "trich", "da-quyet.json")
        data = doc_file(path, {})
        data[id_muc] = {"nhan": bool(nhan), "khoa": khoa, "luc": bay_gio()}
        ghi_file(path, data)
    return {"khoa": khoa, "nhan": bool(nhan)}


def _dat_o(h: dict, khoa: str, value) -> None:
    m = _KHOA_HANG.match(khoa)
    if m:
        ds, i = m.group(1), int(m.group(2))
        # đổi trường định danh thì vết các ô khác của hàng đi theo
        with sua_hang(h, ds, i):
            h[ds][i][m.group(3)] = value
        return
    dau, cham, duoi = khoa.partition(".")
    if cham:
        if not isinstance(h.get(dau), dict):
            h[dau] = {}
        h[dau][duoi] = value
    else:
        h[dau] = value


# ── gói việc ──

def _module(loai: str):
    return importlib.import_module(f"modules.baocao_ktnl.{_MODULE[loai]}")


def goi_viec(thu_muc: str, loai: str | None = None, *, tat_ca: bool = False) -> list[GoiViec]:
    """
    Các gói chưa xong (hoặc tất cả khi `tat_ca`).

    loai=None: trích và ảnh; thêm viết khi không còn gói trích (facts còn đổi).
    """
    out: list[GoiViec] = []
    xong = trang_thai(thu_muc)
    hien_hanh: dict[str, set] = {}
    con_trich = False
    for name in ((loai,) if loai else LOAI):
        if name == "viet":
            if loai is None and con_trich:
                continue
            # gói viết tự quyết theo vết và facts, không theo trạng thái
            out += _module(name).goi_viet(thu_muc, tat_ca=tat_ca)
            continue
        module = _module(name)
        goi = module.goi_trich(thu_muc) if name == "trich" else module.goi_anh(thu_muc)
        hien_hanh[name] = {g.ma for g in goi}
        chua = [g for g in goi if tat_ca or not (xong.get(g.ma) or {}).get("xong")]
        con_trich = con_trich or (name == "trich" and bool(chua))
        out += chua
    # gói không còn hiện hành bị quên: nguồn quay về bản cũ thì phải làm lại
    cu = [ma for ma, v in xong.items()
          if v.get("loai") in hien_hanh and ma not in hien_hanh[v["loai"]]]
    if cu:
        with khoa_ghi(thu_muc):
            data = trang_thai(thu_muc)
            for ma in cu:
                data.pop(ma, None)
            ghi_file(duong(thu_muc, "viec", "trang-thai.json"), data)
    return out


def ap_dung(thu_muc: str, goi: GoiViec, ket_qua: dict, *, giu_can_xem: bool = False) -> ApDung:
    """
    Kiểm rồi ghi kết quả của một gói.

    `giu_can_xem`: nộp lại một phần gói thì giữ các mục cần xem của phần đã nhận.
    """
    module = _module(goi.loai)
    with khoa_ghi(thu_muc):
        h = ho_so.doc(thu_muc)
        truoc = set(ho_so.kiem(h))
        cap_nhat_vet(h)
        h_moi, result = module.ap(thu_muc, h, goi, ket_qua)
        moi = [e for e in ho_so.kiem(h_moi) if e not in truoc]
        if moi:
            raise KetQuaSai(moi)
        ho_so.ghi(thu_muc, h_moi)
        muc = result.can_xem
        if giu_can_xem and goi.loai == "trich":
            muc = [m for m in can_xem(thu_muc).get(goi.ma, [])
                   if m.get("loai") != "bi_loai" and m not in muc] + muc
        dat_can_xem(thu_muc, goi.ma, muc)
        _dat_trang_thai(thu_muc, goi, True)
    return result


def _noi_dung(thu_muc: str, goi: GoiViec):
    text = (goi.du_lieu + "\n\nTrả về đúng một đối tượng JSON theo khuôn:\n"
            + json.dumps(goi.khuon, ensure_ascii=False))
    if not goi.anh:
        return text
    parts = [{"type": "text", "text": text}]
    for a in goi.anh:
        with open(ho_so.duong_dan_trong(thu_muc, a["file"]), "rb") as f:
            data = base64.b64encode(f.read()).decode("ascii")
        parts.append({"type": "text", "text": f"Ảnh mã {a['ma']}:"})
        parts.append({"type": "image_url",
                      "image_url": {"url": f"data:image/jpeg;base64,{data}"}})
    return parts


def chay_api(thu_muc: str, goi_list: list[GoiViec], tien_trinh=None) -> dict:
    """Gửi từng gói cho dịch vụ AI; phần đã xong được giữ khi phần sau lỗi."""
    from modules.ktnl import ai_assist

    out: dict = {"xong": [], "loi": [], "dung_som": False}
    lien_tiep = 0
    for n, goi in enumerate(goi_list):
        if tien_trinh:
            tien_trinh(int(100 * n / len(goi_list)), goi.ma)
        try:
            messages = [{"role": "system", "content": goi.chi_dan},
                        {"role": "user", "content": _noi_dung(thu_muc, goi)}]
            for lan in (1, 2):
                reply = ai_assist.chat(messages, json_mode=True)
                try:
                    ap_dung(thu_muc, goi, doc_json(reply))
                    break
                except KetQuaSai as exc:
                    if lan == 2:
                        raise
                    messages = messages + [
                        {"role": "assistant", "content": reply},
                        {"role": "user", "content": "Kết quả chưa đạt:\n- " + "\n- ".join(exc.loi)
                         + "\nHãy sửa và trả lại toàn bộ JSON."}]
            out["xong"].append(goi.ma)
            lien_tiep = 0
        except (KetQuaSai, ai_assist.AiError) as exc:
            loi = exc.loi if isinstance(exc, KetQuaSai) else [str(exc)]
            out["loi"].append({"ma": goi.ma, "loi": loi})
            with khoa_ghi(thu_muc):
                _dat_trang_thai(thu_muc, goi, False, loi)
            if isinstance(exc, KetQuaSai):
                lien_tiep = 0
                continue
            lien_tiep += 1
            if (isinstance(exc, ai_assist.AiDisabled) or exc.code in (401, 403, 404)
                    or lien_tiep >= 3):
                out["dung_som"] = True
                break
    return out


def xuat_goi(thu_muc: str, loai: str | None = None) -> list[dict]:
    """Ghi các gói chưa xong ra viec/<mã>.json cho AI agent."""
    goi_list = goi_viec(thu_muc, loai)
    hien_hanh = {g.ma for g in goi_list}
    folder = duong(thu_muc, "viec")
    os.makedirs(folder, exist_ok=True)
    loai_xoa = (loai,) if loai else LOAI
    ten_goi = re.compile(r"^(%s)-[a-z0-9-]*-[0-9a-f]{10}\.json$" % "|".join(loai_xoa))
    for name in os.listdir(folder):
        if ten_goi.match(name) and name[:-5] not in hien_hanh:
            os.unlink(os.path.join(folder, name))
    out = []
    for g in goi_list:
        path = os.path.join(folder, g.ma + ".json")
        ghi_file(path, {
            "ma": g.ma, "loai": g.loai, "nhom": g.nhom, "chi_dan": g.chi_dan,
            "du_lieu": g.du_lieu, "khuon": g.khuon, "anh": g.anh,
            "cach_nop": "Ghi một đối tượng JSON theo khuôn ra file rồi chạy: "
                        f"python -m modules.baocao_ktnl nop <thư mục dự án> {g.ma} <file.json>"})
        out.append({"ma": g.ma, "loai": g.loai, "file": path, "anh": [a["file"] for a in g.anh]})
    return out


def nop(thu_muc: str, ma: str, path: str) -> ApDung:
    """Nhận kết quả của agent; gói được dựng lại, không tin nội dung viec/<mã>.json."""
    loai = ma.split("-", 1)[0]
    goi = None
    if loai in LOAI:
        goi = next((g for g in goi_viec(thu_muc, loai, tat_ca=True) if g.ma == ma), None)
    if goi is None:
        raise ho_so.HoSoError("Gói đã cũ hoặc không có, hãy chạy lại lệnh viec.")
    try:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read(5_000_001)
    except (OSError, UnicodeDecodeError) as exc:
        raise ho_so.HoSoError(f"Không đọc được file kết quả: {path}") from exc
    if len(text) > 5_000_000:
        raise ho_so.HoSoError("File kết quả lớn quá 5 MB.")
    return ap_dung(thu_muc, goi, doc_json(text), giu_can_xem=True)
