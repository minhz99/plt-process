"""Kho dự án của màn hình web: gốc cố định, mã dự án, tên file an toàn, tải lên, đóng gói."""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import io
import json
import os
import posixpath
import re
import secrets
import shutil
import tempfile
import threading
import time
import unicodedata
import zipfile

from modules.baocao_ktnl import ho_so, viec

BIEN_GOC = "PLT_BAOCAO_KTNL_DIR"
FILE_DU_AN = "du-an.json"
DA_XOA = "da-xoa"
FILE_GP = "ra/giai-phap.xlsx"
DUOI_ANH = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif")
MAX_DOAN_TEN = 100
MAX_DUONG = 180
MAX_CAP = 8
KHOI = 1 << 20
_CHO_DOI_TEN = (0.05, 0.1, 0.2, 0.25, 0.3)     # giây, thử lại khi file còn bị giữ
_MA = re.compile(r"[0-9a-f]{12}")
_CAM = re.compile('[<>:"|?*\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]')
_DANH_RIENG = frozenset(["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
                        + [f"{k}{n}" for k in ("COM", "LPT") for n in "0123456789¹²³"])
_DA_NEN = (".zip", ".rar", ".7z", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".docx",
           ".xlsx", ".xlsm", ".pdf")
_KHOA_TEN = threading.Lock()

VAI_TRO = {"dlnl": "Excel dữ liệu năng lượng", "gp": "Excel giải pháp", "kew": "Dữ liệu đo KEW",
           "kew_ket_qua": "Thư mục kết quả KEW"}
TEN_LOAI = {"dlnl": VAI_TRO["dlnl"], "gp": VAI_TRO["gp"], "kew": VAI_TRO["kew"],
            "nen": "Gói nén", "docx": "Tài liệu Word", "xlsx": "Excel khác", "pdf": "PDF",
            "txt": "Văn bản", "md": "Văn bản", "csv": "Văn bản", "anh": "Ảnh",
            "kew_excel": "Excel hiện trường / KEW", "kew_docx": "Kết quả KEW (Word)"}


class LoiApi(Exception):
    """Lỗi trả thẳng cho trang: `{"error", "code"}` kèm mã HTTP."""

    def __init__(self, ma_loi: str, thong_bao: str, http: int = 400, **them):
        super().__init__(thong_bao)
        self.ma_loi, self.thong_bao, self.http, self.them = ma_loi, thong_bao, http, them


def sai(thong_bao: str) -> LoiApi:
    return LoiApi("khong_hop_le", thong_bao, 400)


def khong_co(thong_bao: str = "Không tìm thấy.") -> LoiApi:
    return LoiApi("khong_co", thong_bao, 404)


# ── gốc và dự án ──

def goc() -> str:
    """Đọc lại mỗi lần gọi để test và người dùng đổi được bằng biến môi trường."""
    path = os.environ.get(BIEN_GOC, "").strip()
    if not path:
        if os.name == "nt":
            base = os.environ.get("LOCALAPPDATA") or os.path.join(
                os.path.expanduser("~"), "AppData", "Local")
        else:
            base = os.path.join(os.path.expanduser("~"), ".local", "share")
        path = os.path.join(base, "plt-process", "bao-cao-ktnl")
    return os.path.abspath(path)


def thu_muc(ma: str) -> str:
    if not isinstance(ma, str) or not _MA.fullmatch(ma):
        raise khong_co("Không có dự án này.")
    path = os.path.join(goc(), ma)
    if os.path.islink(path) or not os.path.isfile(os.path.join(path, ho_so.TEN_FILE)):
        raise khong_co("Không có dự án này.")
    return path


def doc_du_an(folder: str) -> dict:
    return viec.doc_file(os.path.join(folder, FILE_DU_AN), {})


def ten_hop_le(ten) -> str:
    if not isinstance(ten, str):
        raise sai("Tên dự án phải là chữ.")
    ten = " ".join(ho_so._XML_CAM.sub("", ten).split())
    if not ten:
        raise sai("Hãy nhập tên dự án.")
    if len(ten) > 200:
        raise sai("Tên dự án tối đa 200 ký tự.")
    return ten


def tao_du_an(ten, nganh) -> dict:
    ten = ten_hop_le(ten)
    if nganh not in ho_so.NGANH:
        raise sai("Hãy chọn loại cơ sở.")
    root = goc()
    os.makedirs(root, exist_ok=True)
    ma = secrets.token_hex(6)
    tam = os.path.join(root, f".tam-{ma}")
    try:
        h = ho_so.tao(tam)
        h["nganh"] = nganh
        h["thong_tin_chung"]["ten"] = ten
        ho_so.ghi(tam, h)
        viec.ghi_file(os.path.join(tam, FILE_DU_AN),
                      {"ten": ten, "tao_luc": viec.bay_gio()})
        os.replace(tam, os.path.join(root, ma))
    finally:
        shutil.rmtree(tam, ignore_errors=True)
    return {"ma": ma, "ten": ten, "nganh": nganh}


def liet_ke() -> list[dict]:
    root = goc()
    out = []
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return out
    for ma in names:
        try:
            folder = thu_muc(ma)
        except LoiApi:
            continue
        info = doc_du_an(folder)
        item = {"ma": ma, "ten": str(info.get("ten") or ma), "nganh": None,
                "tao_luc": info.get("tao_luc"), "sua_luc": None}
        try:
            mtime = os.path.getmtime(os.path.join(folder, ho_so.TEN_FILE))
            item["sua_luc"] = datetime.datetime.fromtimestamp(mtime).isoformat(timespec="seconds")
            item["nganh"] = ho_so.doc(folder).get("nganh")
        except (OSError, ho_so.HoSoError) as exc:
            item["loi"] = sach_loi(str(exc), folder)
        out.append(item)
    return sorted(out, key=lambda x: x["sua_luc"] or "", reverse=True)


def doi_ten(folder: str, ten) -> str:
    ten = ten_hop_le(ten)
    info = doc_du_an(folder)
    info["ten"] = ten
    viec.ghi_file(os.path.join(folder, FILE_DU_AN), info)
    return ten


def xoa_du_an(folder: str) -> None:
    """Chuyển vào `da-xoa`, không xoá hẳn."""
    kho = os.path.join(goc(), DA_XOA)
    os.makedirs(kho, exist_ok=True)
    stem = f"{os.path.basename(folder)}-{datetime.datetime.now():%Y%m%d-%H%M%S}"
    dest, n = os.path.join(kho, stem), 2
    while os.path.exists(dest):
        dest, n = os.path.join(kho, f"{stem}-{n}"), n + 1
    for cho in (*_CHO_DOI_TEN, None):
        try:
            os.rename(folder, dest)
            return
        except OSError as exc:      # Windows: trình quét virus... có thể giữ file trong chốc lát
            if cho is None:
                raise LoiApi("ban", "Không chuyển được dự án. Hãy đóng các file của dự án rồi "
                             "thử lại.", 409) from exc
            time.sleep(cho)


def phien_ban(folder: str) -> str:
    with open(os.path.join(folder, ho_so.TEN_FILE), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def sach_loi(text, folder: str | None = None) -> str:
    """Bỏ đường dẫn tuyệt đối của dự án và của gốc khỏi chữ gửi ra ngoài."""
    text = str(text)
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    paths = {}
    for path, thay in ((tempfile.gettempdir(), "thư mục tạm"),
                       (os.path.expanduser("~"), "thư mục người dùng"),
                       (repo, "thư mục phần mềm"), (goc(), "dự án"), (folder, "dự án")):
        if path:
            for p in (path, os.path.realpath(path)):
                if os.path.dirname(p) != p:         # không thay ổ đĩa hay "/"
                    paths[p] = thay
    for path in sorted(paths, key=len, reverse=True):
        for form in {path, path.replace("\\", "/"), path.replace("/", "\\"),
                     path.replace("\\", "\\\\")}:
            text = text.replace(form + "/", "").replace(form + "\\", "").replace(form, paths[path])
    return text


# ── tên file, tải lên ──

def ten_an_toan(duong) -> str:
    """Đường dẫn tương đối an toàn trên cả Windows lẫn Linux; sai thì LoiApi 400."""
    if not isinstance(duong, str) or not duong:
        raise sai("Tên file đang trống.")
    norm = duong.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        raise sai("Tên file không được là đường dẫn tuyệt đối.")
    parts = norm.split("/")
    if len(parts) > MAX_CAP:
        raise sai("Thư mục lồng quá sâu (tối đa 8 cấp).")
    out = []
    for part in parts:
        part = _CAM.sub("_", unicodedata.normalize("NFC", part))
        if part in (".", ".."):
            raise sai("Tên file không được chứa '.' hoặc '..' làm thư mục.")
        part = part.rstrip(". ")
        if not part or part.startswith("."):
            raise sai("Tên file không hợp lệ.")
        if part.split(".")[0].rstrip().upper() in _DANH_RIENG:
            raise sai(f"Tên '{part}' dành riêng cho Windows, hãy đổi tên.")
        if len(part) > MAX_DOAN_TEN:
            stem, ext = os.path.splitext(part)
            ext = ext[:20]
            part = stem[:MAX_DOAN_TEN - len(ext)].rstrip(". ") + ext
        out.append(part)
    result = "/".join(out)
    if len(result) > MAX_DUONG:
        raise sai("Đường dẫn file quá dài, hãy rút ngắn tên thư mục.")
    return result


def _bam(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(KHOI), b""):
            digest.update(block)
    return digest.hexdigest()


def tai_len(folder: str, duong, stream, do_dai: int, tu_thu_muc: bool) -> dict:
    """Ghi thân yêu cầu xuống đĩa theo khối rồi đặt vào `nguon/` hoặc `anh/`."""
    rel = ten_an_toan(duong)
    dau, _gach, duoi = rel.partition("/")
    if tu_thu_muc and duoi and dau.lower() in ("nguon", "anh"):
        rel = duoi      # người dùng chọn đúng thư mục "nguon"/"anh": không lồng thêm một cấp
    goc_con = "anh" if not tu_thu_muc and rel.lower().endswith(DUOI_ANH) else "nguon"
    rel = f"{goc_con}/{rel}"
    ho_so.duong_dan_trong(folder, rel)
    tam_dir = viec.duong(folder, "viec", "tam")
    os.makedirs(tam_dir, exist_ok=True)
    tam = os.path.join(tam_dir, secrets.token_hex(8))
    try:
        co = 0
        with open(tam, "wb") as f:
            while co <= do_dai:
                block = stream.read(KHOI)
                if not block:
                    break
                co += len(block)
                f.write(block)
        if co != do_dai:
            raise sai("Tải lên bị đứt giữa chừng, hãy thử lại.")
        with _KHOA_TEN:
            stem, ext = posixpath.splitext(rel)
            dich, n = rel, 2
            while os.path.lexists(full := ho_so.duong_dan_trong(folder, dich)):
                if tu_thu_muc and os.path.isfile(full) and os.path.getsize(full) == co \
                        and _bam(full) == _bam(tam):
                    return {"duong_dan": dich, "co": co, "trung": True}
                dich, n = f"{stem} ({n}){ext}", n + 1
            try:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                ho_so._thay(tam, full)
            except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
                raise sai("Tên thư mục trùng với tên một file đã có.") from exc
        return {"duong_dan": dich, "co": co, "trung": False}
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tam)


# ── danh sách file ──

def file_tren_dia(folder: str) -> dict[str, tuple[int, int]]:
    """{đường dẫn: (kích thước, mtime)} của nguon/ và anh/ (trừ anh/chuyen)."""
    out = {}
    for top in ("nguon", "anh"):
        for dir_path, dirs, files in os.walk(os.path.join(folder, top), followlinks=False):
            rel_dir = os.path.relpath(dir_path, folder).replace(os.sep, "/")
            dirs[:] = sorted(d for d in dirs
                             if not os.path.islink(os.path.join(dir_path, d))
                             and not (rel_dir == "anh" and d == "chuyen"))
            for name in sorted(files):
                path = os.path.join(dir_path, name)
                if os.path.islink(path):
                    continue
                with contextlib.suppress(OSError):
                    st = os.stat(path)
                    out[f"{rel_dir}/{name}"] = (st.st_size, st.st_mtime_ns)
    return out


def ghi_da_quet(folder: str, files: dict) -> None:
    viec.ghi_file(viec.duong(folder, "viec", "da-quet.json"),
                  {k: list(v) for k, v in files.items()})


def danh_sach_tep(folder: str) -> dict:
    from modules.baocao_ktnl import nguon

    index = nguon.chi_muc(folder)
    theo_duong = {t["duong_dan"]: t for t in index.get("tep") or []}
    theo_ma = {t["ma"]: t for t in index.get("tep") or []}
    bo_qua = index.get("bo_qua") or []
    ly_do = {b["duong_dan"] for b in bo_qua}
    da_quet = viec.doc_file(viec.duong(folder, "viec", "da-quet.json"), {})
    disk = file_tren_dia(folder)
    chon = ho_so.doc(folder).get("tep") or {}

    def mot(rel: str, co: int, entry: dict | None, quet: bool, trong_nen: str | None) -> dict:
        loai = entry.get("loai") if entry else None
        duoc = []
        if rel.lower().endswith((".xlsx", ".xlsm")):
            duoc = ["dlnl", "gp"]
        elif loai in ("kew", "nen") or rel.lower().endswith((".zip", ".rar")):
            duoc = ["kew"]
        return {"duong_dan": rel, "ten": posixpath.basename(rel), "co": co, "loai": loai,
                "loai_ten": TEN_LOAI.get(loai, ""), "da_quet": quet, "trong_nen": trong_nen,
                "vai_tro": [k for k in VAI_TRO if chon.get(k) == rel], "vai_tro_duoc": duoc,
                "canh_bao": [sach_loi(c, folder) for c in (entry or {}).get("canh_bao") or []]}

    tep = []
    for rel, (co, mtime) in disk.items():
        quet = da_quet.get(rel) == [co, mtime]
        entry = theo_duong.get(rel)
        tep.append(mot(rel, co, entry, quet or rel in ly_do, None))
    for t in index.get("tep") or []:
        if t.get("goc") and t["goc"] in theo_ma:
            tep.append(mot(t["duong_dan"], t.get("co") or 0, t, True,
                           posixpath.basename(theo_ma[t["goc"]]["duong_dan"])))
    vai_tro = {}
    ung_vien = index.get("ung_vien") or {}
    for key, ten in VAI_TRO.items():
        found = []
        for rel in ung_vien.get(key) or []:
            if os.path.exists(os.path.join(folder, *rel.split("/"))):
                found.append(rel)
        if key == "gp" and os.path.isfile(os.path.join(folder, *FILE_GP.split("/"))):
            found.append(FILE_GP)
        dung = chon.get(key)
        con = True
        if dung:
            try:
                con = os.path.exists(ho_so.duong_dan_trong(folder, dung))
            except ho_so.HoSoError:
                con = False
        vai_tro[key] = {"ten": ten, "dang_dung": dung, "ung_vien": found, "con": con}
    return {"tep": tep,
            "bo_qua": [{"duong_dan": b["duong_dan"], "ly_do": sach_loi(b["ly_do"], folder)}
                       for b in bo_qua],
            "vai_tro": vai_tro,
            "canh_bao": [sach_loi(c, folder) for c in index.get("canh_bao") or []],
            "can_quet": {k: list(v) for k, v in disk.items()} != da_quet}


def _duong_trong_du_an(folder: str, duong, cho_phep: tuple) -> tuple[str, str]:
    """(đường dẫn tương đối đã chuẩn, đường dẫn thật) nằm trong một trong các thư mục cho phép."""
    if not isinstance(duong, str) or not duong:
        raise sai("Thiếu đường dẫn file.")
    try:
        full = ho_so.duong_dan_trong(folder, duong)
    except ho_so.HoSoError as exc:
        raise sai("Đường dẫn không hợp lệ.") from exc
    rel = os.path.relpath(full, os.path.realpath(folder)).replace(os.sep, "/")
    if rel != posixpath.normpath(duong.replace("\\", "/")) \
            or not any(rel.startswith(p + "/") for p in cho_phep):
        raise sai("Đường dẫn không được phép.")
    return rel, full


def dat_vai_tro(folder: str, khoa, duong, cu) -> str | None:
    """Người chọn file cho một vai trò; ghi như người sửa, không ghi vết máy."""
    from modules import archive

    if khoa not in VAI_TRO:
        raise sai("Vai trò không hợp lệ.")
    rel = None
    if duong:
        if (duong, khoa) in ((FILE_GP, "gp"), ("nguon", "kew_ket_qua")):
            rel, full = duong, ho_so.duong_dan_trong(folder, duong)
        else:
            rel, full = _duong_trong_du_an(folder, duong, ("nguon", "anh", "trich/giai-nen"))
        if khoa in ("dlnl", "gp"):
            if not (os.path.isfile(full) and rel.lower().endswith((".xlsx", ".xlsm"))):
                raise sai("Hãy chọn một file Excel (.xlsx, .xlsm) đang có.")
        elif khoa == "kew":
            if not (os.path.isfile(full) and (zipfile.is_zipfile(full) or archive.is_rar(full))):
                raise sai("Hãy chọn một file nén ZIP hoặc RAR đang có.")
        elif not os.path.isdir(full):
            raise sai("Hãy chọn một thư mục đang có.")
    with viec.khoa_ghi(folder):
        h = ho_so.doc(folder)
        viec.cap_nhat_vet(h)
        if (h["tep"].get(khoa) or None) != (cu or None):
            raise LoiApi("lech", "File đang dùng vừa được đổi ở nơi khác.", 409,
                         hien_tai=h["tep"].get(khoa))
        h["tep"][khoa] = rel
        h["vet"].pop(f"tep.{khoa}", None)
        ho_so.ghi(folder, h)
    return rel


def xoa_tep(folder: str, duong) -> None:
    """Xoá một bản tải lên, gỡ `tep.*` và ảnh đang trỏ tới nó."""
    from modules.baocao_ktnl import nguon

    rel, full = _duong_trong_du_an(folder, duong, ("nguon", "anh"))
    if not os.path.isfile(full):
        raise khong_co("Không có file này.")
    with viec.khoa_ghi(folder):
        h = ho_so.doc(folder)
        viec.cap_nhat_vet(h)
        try:
            os.unlink(full)
        except OSError as exc:
            raise LoiApi("ban", "Không xoá được. Hãy đóng file rồi thử lại.", 409) from exc
        bo = {rel}
        for t in nguon.chi_muc(folder).get("tep") or []:
            if t["duong_dan"] == rel:
                chuyen = f"anh/chuyen/{t['ma']}.jpg"
                bo.add(chuyen)
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(folder, *chuyen.split("/")))
        for key, value in list(h["tep"].items()):
            if value == rel:
                h["tep"][key] = None
                h["vet"].pop(f"tep.{key}", None)
        h["anh"] = [a for a in h["anh"] if not (isinstance(a, dict) and a.get("file") in bo)]
        for f in bo:
            h["vet"].pop(f"anh[{f}]", None)
        ho_so.ghi(folder, h)


def anh_jpeg(folder: str, file, canh: int, xoay: int) -> bytes:
    """Ảnh mã hoá lại thành JPEG; không bao giờ trả file gốc."""
    from PIL import Image, ImageOps

    from modules.baocao_ktnl import nguon

    cho_phep = {t["duong_dan"] for t in nguon.chi_muc(folder).get("tep") or []
                if t.get("loai") == "anh"}
    cho_phep |= {a.get("file") for a in ho_so.doc(folder).get("anh") or [] if isinstance(a, dict)}
    if not file or file not in cho_phep:
        raise khong_co("Không có ảnh này.")
    nguon._dang_ky_heif()
    canh = min(max(canh, 64), 1600)
    try:
        with Image.open(ho_so.duong_dan_trong(folder, file)) as im:
            out = ImageOps.exif_transpose(im).convert("RGB")
        if xoay in ho_so.GOC_XOAY and xoay:
            out = out.rotate(-xoay, expand=True)
        out.thumbnail((canh, canh))
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=80)
    except (ho_so.HoSoError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError) as exc:
        raise khong_co("Không đọc được ảnh này.") from exc
    return buf.getvalue()


def ten_tai_ve(ten: str, duoi: str) -> str:
    name = _CAM.sub("", str(ten)).replace("/", "").replace("\\", "")
    name = " ".join(name.split())[:120].rstrip(". ")
    return f"Báo cáo KTNL - {name or 'du-an'}{duoi}"


def dong_goi(folder: str):
    """File tạm (tự xoá khi đóng) chứa ZIP cả dự án."""
    out = tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(out, "w", allowZip64=True) as z:
            for dir_path, dirs, files in os.walk(folder, followlinks=False):
                rel_dir = os.path.relpath(dir_path, folder).replace(os.sep, "/")
                dirs[:] = sorted(d for d in dirs
                                 if not os.path.islink(os.path.join(dir_path, d))
                                 and not (rel_dir == "viec" and d == "tam"))
                for name in sorted(files):
                    path = os.path.join(dir_path, name)
                    if os.path.islink(path) or (rel_dir == "viec" and name == ".khoa"):
                        continue
                    arc = name if rel_dir == "." else f"{rel_dir}/{name}"
                    kieu = zipfile.ZIP_STORED if name.lower().endswith(_DA_NEN) \
                        else zipfile.ZIP_DEFLATED
                    z.write(path, arc, compress_type=kieu)
        out.seek(0)
    except BaseException:
        out.close()
        raise
    return out


def doc_json_file(folder: str, *parts: str):
    try:
        with open(os.path.join(folder, *parts), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError):
        return None
