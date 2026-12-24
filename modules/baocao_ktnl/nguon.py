"""Quét nguon/ và anh/ của dự án: phân loại theo nội dung, giải nén, tách đoạn có mã ổn định."""
from __future__ import annotations

import contextlib
import csv
import datetime
import hashlib
import io
import logging
import os
import posixpath
import re
import shutil
import tempfile
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field

from modules.baocao_ktnl import dan_chung, ho_so, kew_chen, viec

LOAI_TAI_LIEU = ("docx", "xlsx", "pdf", "txt", "md", "csv")
MAX_TEP = 1024**3
MAX_GIAI_NEN = 2 * 1024**3
MAX_MUC = 20_000
MAX_OFFICE = 500 * 1024**2
MAX_CAP_NEN = 2
MAX_DOAN = 3000
MAX_CHU = 5_000_000
MAX_DONG_SHEET = 5000
MAX_DONG_TRONG = 200
MAX_TRANG_PDF = 500
MAX_TRANG_ANH = 40
CANH_TRANG = 1600

_DUOI_KHOA = (".key", ".pem", ".pfx", ".p12")
_DLNL_SHEETS = (r"Information", r"Materials", r"Product", r"3\s*Prices", r"Energy",
                r"Consumption\s*rate", r"Baseline")
_CHI_SO = re.compile(r"[\d.,\s%+\-]+")
_SHEET_MBA = ("tổn thất mba", "tt mba khô", "tổn thất mba khô")   # mẫu MBA của công cụ KEW


@dataclass
class KetQuaQuet:
    tep: list = field(default_factory=list)
    bo_qua: list = field(default_factory=list)
    ung_vien: dict = field(default_factory=dict)
    tu_dien: dict = field(default_factory=dict)
    canh_bao: list = field(default_factory=list)


def chi_muc(thu_muc: str) -> dict:
    return viec.doc_file(viec.duong(thu_muc, "trich", "nguon.json"), {})


def doc_doan(thu_muc: str, ma: str) -> dict[str, str]:
    """{mã đoạn: chữ} của một tệp đã tách."""
    out: dict[str, str] = {}
    try:
        with open(viec.duong(thu_muc, "trich", f"{ma}.txt"), encoding="utf-8") as f:
            for line in f.read().split("\n"):
                m = re.match(r"^\[([^\]]+)\]\t(.*)$", line)
                if m:
                    out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def tep_ai(thu_muc: str) -> list[dict]:
    """
    Tệp được đưa cho AI và xếp ảnh: bỏ mọi thứ trong thư mục kết quả KEW.

    Riêng khi docx kết quả KEW nằm thẳng trong nguon/ hoặc anh/ thì không bỏ cả thư mục gốc.
    """
    data = chi_muc(thu_muc)
    folders = set((data.get("ung_vien") or {}).get("kew_ket_qua") or [])
    chosen = (ho_so.doc(thu_muc).get("tep") or {}).get("kew_ket_qua")
    if chosen:
        folders.add(posixpath.normpath(str(chosen).replace("\\", "/")))
    folders -= {"nguon", "anh"}
    out, skip = [], set()
    for t in data.get("tep") or []:         # tệp nén đứng trước nội dung của nó
        if t.get("goc") in skip or any(t["duong_dan"].startswith(f + "/") for f in folders):
            skip.add(t["ma"])
        else:
            out.append(t)
    return out


@contextlib.contextmanager
def duoi_xlsx(path: str):
    """openpyxl từ chối theo đuôi tệp: Excel bị đổi đuôi thì đọc qua bản sao .xlsx."""
    if path.lower().endswith((".xlsx", ".xlsm")):
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="baocao_xlsx_") as tmp:
        copy = os.path.join(tmp, "ban-sao.xlsx")
        shutil.copyfile(path, copy)
        yield copy


def _la_mba(name: str, titles: list) -> bool:
    """Workbook do công cụ KEW sinh ra cho máy biến áp."""
    found = {unicodedata.normalize("NFC", t).strip().lower() for t in titles}
    return unicodedata.normalize("NFC", name).lower().startswith("nx mba") \
        or len(found & set(_SHEET_MBA)) >= 2


def la_nx_mba(path: str) -> bool:
    import openpyxl

    try:
        with duoi_xlsx(path) as readable:
            wb = openpyxl.load_workbook(readable, read_only=True)
            try:
                return _la_mba(os.path.basename(path), wb.sheetnames)
            finally:
                wb.close()
    except Exception:                       # noqa: BLE001
        return False


# ── tách đoạn ──

def _sach(text) -> str:
    text = unicodedata.normalize("NFC", str(text or "")).replace("\x0b", " ").replace("\x0c", " ")
    return " ".join(ho_so._XML_CAM.sub("", text).split())


def _so_excel(v) -> str:
    if isinstance(v, bool):
        return "có" if v else "không"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return ""
        if v == int(v) and abs(v) < 1e15:
            return str(int(v))
        s = f"{v:.10f}".rstrip("0").rstrip(".")
        if "." in s and len(s.split(".")[1]) == 3:
            s += "0"            # để không lẫn với hàng nghìn
        return s.replace(".", ",")
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.strftime("%d/%m/%Y")
    return str(v)


def _toan_chu(row: list) -> bool:
    cells = [c for c in row if c]
    return bool(cells) and not any(_CHI_SO.fullmatch(c) for c in cells)


def _bang(rows: list) -> list[tuple[int, str]]:
    """
    Bảng thành dòng "cột: giá trị | …".

    rows: [(số dòng, [chữ ô theo cột lưới], [ô là phần kéo dài của ô gộp])].
    """
    rows = [r for r in rows if any(r[1])]
    if not rows:
        return []

    def noi(cells, keo):
        return " | ".join(c for c, k in zip(cells, keo) if c and not k)

    width = max(len(r[1]) for r in rows)
    if width <= 2 and not (_toan_chu(rows[0][1])
                           and any(dan_chung.co_don_vi_ngoac(c) for c in rows[0][1])):
        return [(n, ": ".join(c for c, k in zip(cells, keo) if c and not k))
                for n, cells, keo in rows]
    head = next((i for i, (_n, cells, keo) in enumerate(rows[:15])
                 if sum(1 for c, k in zip(cells, keo) if c and not k) >= 2 and _toan_chu(cells)),
                None)
    if head is None:
        return [(n, noi(cells, keo)) for n, cells, keo in rows]
    out = [(n, noi(cells, keo)) for n, cells, keo in rows[:head]]
    n_head, cells, keo = rows[head]
    names = list(cells) + [""] * (width - len(cells))
    out.append((n_head, noi(cells, keo)))
    start = head + 1
    if start < len(rows):
        n2, sub, keo2 = rows[start]
        sub = list(sub) + [""] * (width - len(sub))
        gop = any(keo)
        ho = any(not a and b for a, b in zip(names[:len(cells)], sub))
        if _toan_chu(sub) and (gop or ho):
            last = ""
            for i in range(width):
                last = names[i] or last
                if sub[i]:
                    names[i] = f"{last} / {sub[i]}" if last and last != sub[i] else sub[i]
                elif keo[i:i + 1] == [True]:
                    names[i] = last
            out.append((n2, noi(rows[start][1], keo2)))
            start += 1
    for n, cells, keo in rows[start:]:
        parts = [f"{names[i]}: {c}" if i < len(names) and names[i] else c
                 for i, (c, k) in enumerate(zip(cells, keo)) if c and not k]
        out.append((n, " | ".join(parts)))
    return out


def _doan_docx(path: str) -> list[tuple[str, str]]:
    from docx import Document
    from docx.oxml.ns import qn

    def chu(el) -> str:
        parts = []
        for node in el.iter(qn("w:p"), qn("w:t"), qn("w:tab"), qn("w:br")):
            parts.append((node.text or "") if node.tag == qn("w:t") else " ")
        return _sach("".join(parts))

    def phan_tu(parent):
        for el in parent.iterchildren():
            if el.tag == qn("w:sdt"):
                content = el.find(qn("w:sdtContent"))
                if content is not None:
                    yield from phan_tu(content)
            else:
                yield el

    out, n_doan, n_bang = [], 0, 0
    for el in phan_tu(Document(path).element.body):
        if el.tag == qn("w:p"):
            n_doan += 1
            text = chu(el)
            if text:
                out.append((f"d{n_doan}", text))
        elif el.tag == qn("w:tbl"):
            n_bang += 1
            rows = []
            for i, tr in enumerate(el.findall(qn("w:tr")), 1):
                cells, keo = [], []
                for tc in tr.findall(qn("w:tc")):
                    span = tc.find(f"{qn('w:tcPr')}/{qn('w:gridSpan')}")
                    n = int(span.get(qn("w:val"))) if span is not None else 1
                    text = chu(tc)
                    cells += [text] * n
                    keo += [False] + [True] * (n - 1)
                rows.append((i, cells, keo))
            out += [(f"b{n_bang}-{i}", text) for i, text in _bang(rows)]
    return out


def _doan_xlsx(path: str, canh_bao: list) -> list[tuple[str, str]]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = []
    try:
        for s, ws in enumerate(wb.worksheets, 1):
            rows, trong = [], 0
            cat = ""
            for i, row in enumerate(ws.iter_rows(values_only=True), 1):
                if i > MAX_DONG_SHEET or trong >= MAX_DONG_TRONG:
                    # chỉ cảnh báo khi phần bỏ đi thật sự còn chữ
                    if any(v is not None and str(v).strip() for v in row):
                        cat = f"từ dòng {i}"
                        break
                    if i > MAX_DONG_SHEET + 5000:
                        break
                    continue
                if any(v is not None and str(v).strip() for v in row[200:]):
                    cat = cat or "các cột sau cột 200"
                cells = [_sach(_so_excel(v)) if v is not None else "" for v in row[:200]]
                while cells and not cells[-1]:
                    cells.pop()
                if not cells:
                    trong += 1
                    continue
                trong = 0
                rows.append((i, cells, [False] * len(cells)))
            if cat:
                canh_bao.append(f"sheet '{_sach(ws.title)}' quá giới hạn, bỏ {cat}.")
            if rows:
                lines = _bang(rows)
                out.append((f"s{s}-0", f"Sheet: {_sach(ws.title)}"))
                out += [(f"s{s}-{i}", text) for i, text in lines]
    finally:
        wb.close()
    return out


def _doan_text(path: str, loai: str, canh_bao: list) -> list[tuple[str, str]]:
    with open(path, "rb") as f:
        raw = f.read(MAX_CHU + 1)
    if len(raw) > MAX_CHU:
        canh_bao.append(f"tệp chữ lớn, chỉ đọc {MAX_CHU} byte đầu.")
        raw = raw[:MAX_CHU]
    for enc in ("utf-8-sig", "cp1258", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    if loai == "csv":
        sample = text[:4000]
        sep = max((";", ",", "\t"), key=sample.count)
        try:
            rows = [(i, [_sach(c) for c in r], [False] * len(r))
                    for i, r in enumerate(csv.reader(io.StringIO(text), delimiter=sep), 1)]
        except csv.Error:
            rows = []
        if rows:
            return [(f"d{i}", t) for i, t in _bang(rows)]
    return [(f"d{i}", t) for i, line in enumerate(text.splitlines(), 1) if (t := _sach(line))]


def _doan_pdf(thu_muc: str, path: str, ma: str, canh_bao: list) -> tuple[list, list]:
    import pdfplumber

    out, quet_trang = [], []
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) > MAX_TRANG_PDF:
            canh_bao.append(f"{ma}: chỉ đọc {MAX_TRANG_PDF} trang đầu trong {len(pdf.pages)} trang.")
        for p, page in enumerate(pdf.pages[:MAX_TRANG_PDF], 1):
            if len("".join((page.extract_text() or "").split())) < 20:
                quet_trang.append(p)
                page.close()
                continue
            tables = page.find_tables()
            boxes = [t.bbox for t in tables]

            def ngoai(obj, boxes=boxes):
                if obj.get("object_type") != "char":
                    return True
                x, y = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
                return not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes)

            text = (page.filter(ngoai) if boxes else page).extract_text() or ""
            n = 0
            for line in text.split("\n"):
                line = _sach(line)
                if line:
                    n += 1
                    out.append((f"p{p}-{n}", line))
            for t, table in enumerate(tables, 1):
                rows = []
                for i, row in enumerate(table.extract(), 1):
                    cells = [_sach(c) for c in row]
                    rows.append((i, cells, [c is None for c in row]))
                out += [(f"p{p}-b{t}-{i}", line) for i, line in _bang(rows)]
            page.close()
    if len(quet_trang) > MAX_TRANG_ANH:
        canh_bao.append(f"{ma}: chỉ lấy {MAX_TRANG_ANH} trang ảnh đầu, bỏ "
                        f"{len(quet_trang) - MAX_TRANG_ANH} trang.")
    return out, _anh_trang(thu_muc, path, ma, quet_trang[:MAX_TRANG_ANH])


def _anh_trang(thu_muc: str, path: str, ma: str, trang: list) -> list:
    if not trang:
        return []
    import pypdfium2

    folder = viec.duong(thu_muc, "trich", "trang")
    os.makedirs(folder, exist_ok=True)
    out = []
    pdf = pypdfium2.PdfDocument(path)
    try:
        for p in trang:
            page = pdf[p - 1]
            w, h = page.get_size()
            image = page.render(scale=CANH_TRANG / max(w, h, 1)).to_pil().convert("RGB")
            rel = f"trich/trang/{ma}-p{p}.jpg"
            image.save(viec.duong(thu_muc, *rel.split("/")), "JPEG", quality=80)
            with open(viec.duong(thu_muc, *rel.split("/")), "rb") as f:
                bam = hashlib.sha256(f.read()).hexdigest()
            out.append({"ma": f"{ma}#p{p}-anh", "file": rel, "bam": bam})
    finally:
        pdf.close()
    return out


def _tach(thu_muc: str, entry: dict, path: str, canh_bao: list) -> None:
    ma, loai = entry["ma"], entry["loai"]
    pages: list = []
    rieng: list = []        # cảnh báo của riêng tệp, lần quét sau dùng lại
    entry.pop("loi_doc", None)
    try:
        if loai == "docx":
            doan = _doan_docx(path)
        elif loai == "xlsx":
            with duoi_xlsx(path) as readable:
                doan = _doan_xlsx(readable, rieng)
        elif loai == "pdf":
            doan, pages = _doan_pdf(thu_muc, path, ma, rieng)
        else:
            doan = _doan_text(path, loai, rieng)
    except Exception as exc:                # noqa: BLE001 - tệp hỏng không chặn lần quét
        rieng.append(f"Không đọc được '{entry['duong_dan']}': {type(exc).__name__}.")
        entry["loi_doc"] = True         # lần sau tách lại, không gỡ giá trị cũ
        doan = []
    entry["canh_bao"] = [c if entry["duong_dan"] in c or c.startswith(ma) else
                         f"'{entry['duong_dan']}': {c}" for c in rieng]
    canh_bao += entry["canh_bao"]
    lines = []
    for code, text in doan:
        for i in range(0, len(text), MAX_DOAN):
            duoi = f".{i // MAX_DOAN + 1}" if i else ""
            lines.append(f"[{ma}#{code}{duoi}]\t{text[i:i + MAX_DOAN]}")
    os.makedirs(viec.duong(thu_muc, "trich"), exist_ok=True)
    with open(viec.duong(thu_muc, "trich", f"{ma}.txt"), "w", encoding="utf-8",
              errors="replace") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    entry["so_doan"], entry["trang_anh"] = len(lines), pages


# ── phân loại ──

def _ly_do_bo(name: str, path: str) -> str | None:
    low = name.lower()
    if os.path.islink(path):
        return "liên kết tượng trưng"
    if low.startswith(".env") or low.endswith(_DUOI_KHOA) or low.startswith("id_rsa"):
        return "tệp khoá, mật khẩu"
    if low.startswith("~$"):
        return "tệp tạm của Office"
    if low.startswith("."):
        return "tệp ẩn"
    if low.endswith(".tmp") or low in ("thumbs.db", "desktop.ini"):
        return "tệp tạm của hệ điều hành"
    if os.path.getsize(path) > MAX_TEP:
        return "tệp lớn quá 1 GB"
    return None


def _dang_ky_heif() -> None:
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except (ImportError, OSError):
        pass


def _phan_loai(path: str) -> tuple[str | None, str]:
    """(loại, lý do bỏ)."""
    from PIL import Image

    from modules import archive
    from modules.kew import organize_field_zip as organize

    name = os.path.basename(path)
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                total = sum(i.file_size for i in z.infolist())
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
            return None, "tệp ZIP hỏng"
        office = "docx" if "word/document.xml" in names else \
            "xlsx" if "xl/workbook.xml" in names else None
        if office and total > MAX_OFFICE:
            return None, "nội dung giải nén lớn quá 500 MB"
        if office == "xlsx":
            return _phan_loai_xlsx(path), ""
        return office or "nen", ""
    if archive.is_rar(path):
        return "nen", ""
    if head.startswith(b"%PDF"):
        return "pdf", ""
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return None, "định dạng cũ, hãy lưu lại thành .xlsx/.docx"
    _dang_ky_heif()
    try:
        with Image.open(path) as im:
            fmt = im.format
    except Exception:                       # noqa: BLE001 - không phải ảnh
        fmt = None
    if fmt in ("JPEG", "MPO", "PNG", "HEIF", "BMP", "WEBP"):
        if organize._BMP_RE.match(name):
            return None, "ảnh màn hình máy đo KEW"
        return "anh", ""
    ext = os.path.splitext(name)[1].lower()
    if ext in (".txt", ".md", ".csv"):
        return ext[1:], ""
    return None, "loại tệp không hỗ trợ"


def _phan_loai_xlsx(path: str) -> str:
    with duoi_xlsx(path) as readable:
        return _loai_workbook(readable, os.path.basename(path))


def _loai_workbook(path: str, name: str) -> str:
    import openpyxl

    from modules.kew import organize_field_zip as organize

    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            titles = [ws.title for ws in wb.worksheets]
            first = next(iter(wb.worksheets[0].iter_rows(max_row=1, values_only=True)), ())
        finally:
            wb.close()
    except Exception:                       # noqa: BLE001
        return "xlsx"

    if _la_mba(name, titles):
        return "kew_excel"
    if sum(any(re.search(p, t, re.I) for t in titles) for p in _DLNL_SHEETS) >= 3:
        from modules.ktnl.loader_dlnl import load_dlnl

        try:
            load_dlnl(path, strict=True)
            return "dlnl"
        except Exception:                   # noqa: BLE001
            pass
    if any(re.search(r"Tong\s*hop|Tổng\s*hợp", unicodedata.normalize("NFC", t), re.I)
           for t in titles):
        from modules.ktnl.loader_gp import load_gp

        try:
            load_gp(path, strict=True)
            return "gp"
        except Exception:                   # noqa: BLE001
            pass
    heads = {str(c).strip().lower() for c in first if c is not None}
    if "name" in heads and len(heads & set(organize.FIELD_XLSX_OCR)) >= 2:
        return "kew_excel"
    return "xlsx"


def _xu_ly_nen(thu_muc: str, entry: dict, path: str) -> tuple[str, str]:
    """(loại 'kew' | 'nen', lý do bỏ). Nén thường được giải vào trich/giai-nen/<mã>."""
    from modules import archive
    from modules.kew import organize_field_zip as organize
    from modules.report.gen_word import safe_extract_zip

    goc = viec.duong(thu_muc, "trich", "giai-nen")
    dest = os.path.join(goc, entry["ma"])
    os.makedirs(goc, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".tam-", dir=goc)
    try:
        source = path
        if archive.is_rar(path):
            source = os.path.join(tmp, "doi.zip")
            archive.rar_to_zip(path, source, max_total_bytes=MAX_GIAI_NEN, max_entries=MAX_MUC)
        with zipfile.ZipFile(source) as z:
            infos = z.infolist()
        names = [i.filename.replace("\\", "/") for i in infos]
        if any(organize._DEVICE_MARKER_RE.match(n.rsplit("/", 1)[-1])
               or organize._BMP_RE.match(n.rsplit("/", 1)[-1]) for n in names):
            return "kew", ""
        if len(infos) > MAX_MUC:
            return "nen", "tệp nén có quá nhiều mục"
        if sum(i.file_size for i in infos) > MAX_GIAI_NEN:
            return "nen", "tệp nén giải ra quá lớn"
        if any(i.flag_bits & 0x1 for i in infos):
            return "nen", "tệp nén có mật khẩu"
        if any(n.startswith("/") or re.match(r"^[A-Za-z]:", n) or ".." in n.split("/")
               for n in names):
            return "nen", "tệp nén có đường dẫn không an toàn"
        out = os.path.join(tmp, "ra")
        safe_extract_zip(source, out)
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(out, dest)
        return "nen", ""
    except archive.ArchiveError as exc:
        return "nen", str(exc)
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError) as exc:
        return "nen", f"không giải nén được ({type(exc).__name__})"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _la_kew_ket_qua(name: str) -> bool:
    low = kew_chen._nfc(name)
    return low.endswith(".docx") and not low.startswith("~$") and any(
        low.startswith(prefix) or low == key + ".docx"
        for key, prefix in kew_chen._TIEN_TO.items())


class _Quet:
    def __init__(self, thu_muc: str):
        self.thu_muc = thu_muc
        old = chi_muc(thu_muc)
        self.cu = {t["duong_dan"]: t for t in old.get("tep") or []}
        self.ma = dict(old.get("so") or {})
        self.kq = KetQuaQuet()
        self.theo_bam: dict[str, str] = {}
        self.giu_giai_nen: set[str] = set()
        chosen = (ho_so.doc(thu_muc).get("tep") or {}).get("kew_ket_qua")
        self.kew: set[str] = {posixpath.normpath(str(chosen).replace("\\", "/"))} - {
            "nguon", "anh"} if chosen else set()     # thư mục kết quả KEW
        self.khong_gui: set[str] = set()                    # mã tệp nằm trong đó

    def bo(self, rel: str, ly_do: str) -> None:
        self.kq.bo_qua.append({"duong_dan": rel, "ly_do": ly_do})

    def trong_du_an(self, path: str) -> bool:
        root = os.path.realpath(self.thu_muc)
        try:
            return os.path.commonpath([root, os.path.realpath(path)]) == root
        except ValueError:          # khác ổ đĩa
            return False

    def duyet(self, goc_rel: str, cap: int, goc: str | None) -> None:
        from modules.kew import organize_field_zip as organize

        top = viec.duong(self.thu_muc, *goc_rel.split("/"))
        if not os.path.isdir(top) or os.path.islink(top):
            return
        if not self.trong_du_an(top):
            return self.bo(goc_rel, "trỏ ra ngoài thư mục dự án")
        for folder, dirs, files in os.walk(top, followlinks=False):
            rel_dir = os.path.relpath(folder, self.thu_muc).replace(os.sep, "/")
            if any(organize._DEVICE_MARKER_RE.match(f) for f in files):
                self.kq.canh_bao.append(f"Thư mục '{rel_dir}' chứa file đo KEW chưa nén: hãy nén "
                                        "thành ZIP.")
                self.bo(rel_dir, "file đo KEW chưa nén")
                dirs[:] = []
                continue
            keep = []
            for d in sorted(dirs):
                full = os.path.join(folder, d)
                if os.path.islink(full):
                    self.bo(f"{rel_dir}/{d}", "liên kết tượng trưng")
                elif not self.trong_du_an(full):        # junction của Windows
                    self.bo(f"{rel_dir}/{d}", "trỏ ra ngoài thư mục dự án")
                elif d.startswith(".") or d == "__MACOSX" or (rel_dir == "anh" and d == "chuyen"):
                    continue
                else:
                    keep.append(d)
            dirs[:] = keep
            if rel_dir not in ("nguon", "anh") and any(_la_kew_ket_qua(f) for f in files):
                self.kew.add(rel_dir)
            for name in sorted(files):
                self.tep(os.path.join(folder, name), f"{rel_dir}/{name}", cap, goc)

    def tep(self, path: str, rel: str, cap: int, goc: str | None) -> None:
        try:
            ly_do = _ly_do_bo(os.path.basename(path), path)
            if not ly_do and not self.trong_du_an(path):
                ly_do = "trỏ ra ngoài thư mục dự án"
            if ly_do:
                return self.bo(rel, ly_do)
            stat = os.stat(path)
            prev = self.cu.get(rel)
            if prev and prev["bam"] and prev["co"] == stat.st_size and prev["mtime"] == stat.st_mtime_ns:
                bam = prev["bam"]
            else:
                digest = hashlib.sha256()
                with open(path, "rb") as f:
                    for block in iter(lambda: f.read(1 << 20), b""):
                        digest.update(block)
                bam = digest.hexdigest()
        except OSError:
            return self.bo(rel, "không đọc được tệp")
        same = prev if prev and prev["bam"] == bam else None
        if same:
            loai = same["loai"]
        else:
            loai, ly_do = _phan_loai(path)
            if loai is None:
                return self.bo(rel, ly_do)
        if rel not in self.ma:
            number = max((int(c[1:]) for c in self.ma.values()), default=0) + 1
            self.ma[rel] = f"T{number:02d}"
        entry = {"ma": self.ma[rel], "duong_dan": rel, "loai": loai, "bam": bam,
                 "co": stat.st_size, "mtime": stat.st_mtime_ns, "so_doan": 0, "trang_anh": [],
                 "trung_voi": self.theo_bam.get(bam), "goc": goc}
        if loai == "docx" and _la_kew_ket_qua(os.path.basename(rel)):
            entry["loai"] = loai = "kew_docx"
        self.kq.tep.append(entry)
        # chỉ tính trùng giữa các tệp được gửi: bản trong thư mục KEW không làm mất bản ngoài
        if goc in self.khong_gui or any(rel.startswith(f + "/") for f in self.kew):
            self.khong_gui.add(entry["ma"])
        else:
            self.theo_bam.setdefault(bam, entry["ma"])
        if entry["trung_voi"]:
            return None
        if loai in ("nen", "kew"):
            self.nen(entry, path, cap, same)
        elif loai in LOAI_TAI_LIEU:
            txt = viec.duong(self.thu_muc, "trich", f"{entry['ma']}.txt")
            if same and not same.get("trung_voi") and not same.get("loi_doc") \
                    and os.path.isfile(txt):
                entry["so_doan"], entry["trang_anh"] = same["so_doan"], same["trang_anh"]
                entry["canh_bao"] = same.get("canh_bao") or []
                self.kq.canh_bao += entry["canh_bao"]
            else:
                _tach(self.thu_muc, entry, path, self.kq.canh_bao)
        return None

    def nen(self, entry: dict, path: str, cap: int, same: dict | None) -> None:
        if entry["loai"] == "kew":
            return
        dest_rel = f"trich/giai-nen/{entry['ma']}"
        if cap >= MAX_CAP_NEN:
            return self.bo(entry["duong_dan"], "tệp nén lồng quá 2 cấp")
        if not (same and os.path.isdir(viec.duong(self.thu_muc, *dest_rel.split("/")))):
            loai, ly_do = _xu_ly_nen(self.thu_muc, entry, path)
            entry["loai"] = loai
            if ly_do:
                entry["bam"] = ""       # lần sau thử lại
                return self.bo(entry["duong_dan"], ly_do)
            if loai == "kew":
                return
        self.giu_giai_nen.add(entry["ma"])
        self.duyet(dest_rel, cap + 1, entry["ma"])
        return None


def _la_file_do(name: str) -> bool:
    from modules.kew import organize_field_zip as organize

    name = name.rsplit("/", 1)[-1]
    return name.lower().endswith(".kew") or bool(organize._BMP_RE.match(name))


def _crc_co(path: str) -> tuple[int, int]:
    """(CRC, kích thước), cùng kiểu với mục trong ZIP."""
    crc = co = 0
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            crc, co = zlib.crc32(block, crc), co + len(block)
    return crc, co


def _cac_goi_kew(thu_muc: str, so: dict) -> dict[str, list[str]]:
    """viec/goi-kew.json thành {thư mục: [đường dẫn tương đối các gói còn đó]}."""
    out = {}
    for top, rels in so.items():
        rels = [rels] if isinstance(rels, str) else rels
        con = [r for r in rels if zipfile.is_zipfile(os.path.join(thu_muc, *r.split("/")))]
        if con:
            out[top] = con
    return out


def _thuoc_goi_kew(path: str) -> bool:
    """File đo (.KEW, ảnh màn hình PS-SD) hoặc Excel hiện trường; file khác để nguyên chỗ."""
    from modules.kew import organize_field_zip as organize

    name = os.path.basename(path)
    low = name.lower()
    if _la_file_do(name):
        return True
    if not low.endswith((".xlsx", ".xlsm")) or name.startswith("~$"):
        return False
    # Excel kết quả KEW (cạnh docx kết quả) và nhận xét MBA không phải Excel hiện trường
    if any(_la_kew_ket_qua(f) for f in os.listdir(os.path.dirname(path))) or la_nx_mba(path):
        return False
    loai = _phan_loai_xlsx(path)
    if loai != "xlsx":
        return loai == "kew_excel"
    try:
        return bool(organize.read_plans_from_excel(path)[0])
    except Exception:                       # noqa: BLE001 - không phải kế hoạch hiện trường
        return False


def nen_thu_muc_kew(thu_muc, tien_trinh=None) -> list[str]:
    """
    Nén file đo KEW thô trong nguon/ thành ZIP; trả đường dẫn (tương đối) các ZIP đã ghi.

    Mỗi thư mục con cấp một của nguon/ có file đo thành một gói. File đến sau của cùng thư mục
    được gộp vào gói công cụ đã tạo (ghi trong viec/goi-kew.json); bản giống hệt thì bỏ. File
    đo trùng tên mà khác nội dung là đợt đo khác: cả đợt mới vào gói riêng, gói cũ giữ nguyên.
    Lỗi giữa chừng thì giữ nguyên thư mục (lần quét sẽ cảnh báo thư mục chưa nén).
    """
    from modules.kew import organize_field_zip as organize

    thu_muc = os.path.abspath(os.fspath(thu_muc))
    root = os.path.join(thu_muc, "nguon")
    so_goi = viec.duong(thu_muc, "viec", "goi-kew.json")
    da_tao = viec.doc_file(so_goi, {})

    def duyet(top: str):
        for folder, dirs, files in os.walk(top, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(folder, d)))
            yield folder, [f for f in sorted(files) if not os.path.islink(os.path.join(folder, f))]

    goi_cu = _cac_goi_kew(thu_muc, da_tao)
    nhom = set(goi_cu)
    for folder, files in duyet(root):
        if any(organize._DEVICE_MARKER_RE.match(f) for f in files):
            rel = os.path.relpath(folder, root)
            nhom.add("" if rel == "." else rel.split(os.sep)[0])
    out = []
    for top in sorted(nhom):
        base = os.path.join(root, top) if top else root
        if top:
            paths = [os.path.join(folder, f) for folder, files in duyet(base) for f in files]
        elif os.path.isdir(root):
            # file đo nằm thẳng trong nguon/
            paths = [os.path.join(root, f) for f in sorted(os.listdir(root))
                     if os.path.isfile(os.path.join(root, f))
                     and not os.path.islink(os.path.join(root, f))]
        else:
            paths = []
        paths = [p for p in paths if _thuoc_goi_kew(p)]
        if not paths:
            continue
        moi = {os.path.relpath(p, base).replace(os.sep, "/"): p for p in paths}
        cac_goi = goi_cu.get(top, [])
        tam = None
        try:
            vet = {arc: _crc_co(path) for arc, path in moi.items()}
            # chọn gói không có file đo nào trùng tên khác nội dung; nhiều gói thì lấy gói
            # khớp nhiều nhất, bằng nhau thì gói mới nhất
            chon, them, khop_nhat = None, moi, -1
            for rel in cac_goi:
                with zipfile.ZipFile(os.path.join(thu_muc, *rel.split("/"))) as z:
                    co = {i.filename: (i.CRC, i.file_size) for i in z.infolist()}
                if any(arc in co and co[arc] != vet[arc] and _la_file_do(arc) for arc in moi):
                    continue
                khac = {arc: p for arc, p in moi.items() if co.get(arc) != vet[arc]}
                if len(moi) - len(khac) >= khop_nhat:
                    chon, them, khop_nhat = rel, khac, len(moi) - len(khac)
            if them:                                # giống hệt hết thì chỉ bỏ bản rời
                if chon:
                    dest = os.path.join(thu_muc, *chon.split("/"))
                else:
                    stem = top or "du-lieu-do-kew"
                    dest, n = os.path.join(root, stem + ".zip"), 2
                    while os.path.exists(dest):
                        dest, n = os.path.join(root, f"{stem} ({n}).zip"), n + 1
                tam_dir = viec.duong(thu_muc, "viec", "tam")
                os.makedirs(tam_dir, exist_ok=True)
                fd, tam = tempfile.mkstemp(dir=tam_dir, suffix=".zip")
                os.close(fd)
                with zipfile.ZipFile(tam, "w", zipfile.ZIP_DEFLATED,
                                     strict_timestamps=False) as z:
                    if chon:
                        with zipfile.ZipFile(dest) as truoc:
                            for info in truoc.infolist():
                                if info.filename not in them:   # Excel khác thì lấy bản mới
                                    z.writestr(info, truoc.read(info))
                    for i, (arc, path) in enumerate(them.items()):
                        if tien_trinh:
                            tien_trinh(int(100 * i / len(them)), "Nén file đo KEW")
                        z.write(path, arc)
                ho_so._thay(tam, dest)
        except (OSError, ValueError, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
            logging.getLogger(__name__).warning("Không nén được file đo KEW: %s",
                                                type(exc).__name__)
            continue
        finally:
            if tam:
                with contextlib.suppress(OSError):
                    os.unlink(tam)
        if them:
            rel = os.path.relpath(dest, thu_muc).replace(os.sep, "/")
            out.append(rel)
            da_tao[top] = cac_goi if rel in cac_goi else cac_goi + [rel]
            viec.ghi_file(so_goi, da_tao)
        for path in paths:
            with contextlib.suppress(OSError):
                os.unlink(path)
        if top:
            for folder, _dirs, _files in os.walk(base, topdown=False, followlinks=False):
                with contextlib.suppress(OSError):
                    os.rmdir(folder)         # chỉ xoá được thư mục đã trống
    return out


def _ung_vien(tep: list) -> dict[str, list]:
    goc = [t for t in tep if not t.get("trung_voi")]
    thu_muc_kq = sorted({t["duong_dan"].rsplit("/", 1)[0] for t in tep
                         if _la_kew_ket_qua(t["duong_dan"].rsplit("/", 1)[-1])})
    # cùng nội dung ở trong và ngoài thư mục KEW là một ứng viên, lấy bản ngoài
    mot: dict = {}
    for t in sorted(goc, key=lambda t: any(t["duong_dan"].startswith(f + "/") for f in thu_muc_kq)):
        mot.setdefault((t["loai"], t["bam"] or t["duong_dan"]), t)
    goc = [t for t in goc if mot[(t["loai"], t["bam"] or t["duong_dan"])] is t]
    out = {k: [t["duong_dan"] for t in goc if t["loai"] == k] for k in ("dlnl", "gp")}
    out["kew"] = [t["duong_dan"] for t in goc if t["loai"] == "kew" and not (
        t["duong_dan"].lower().endswith("_processed.zip")
        and t["duong_dan"].rsplit("/", 1)[0] in thu_muc_kq)]
    out["kew_ket_qua"] = thu_muc_kq
    return out


def quet(thu_muc) -> KetQuaQuet:
    """Quét nguon/ và anh/, ghi trich/nguon.json, điền `tep` còn trống."""
    thu_muc = os.path.abspath(os.fspath(thu_muc))
    ho_so.doc(thu_muc)
    state = _Quet(thu_muc)
    for goc in ("nguon", "anh"):
        state.duyet(goc, 0, None)
    kq = state.kq
    giai_nen = viec.duong(thu_muc, "trich", "giai-nen")
    if os.path.isdir(giai_nen):
        for name in os.listdir(giai_nen):
            if name not in state.giu_giai_nen:
                shutil.rmtree(os.path.join(giai_nen, name), ignore_errors=True)
    kq.ung_vien = _ung_vien(kq.tep)
    so_goi = viec.doc_file(viec.duong(thu_muc, "viec", "goi-kew.json"), {})
    for rels in _cac_goi_kew(thu_muc, so_goi).values():
        if len(rels) > 1:
            kq.canh_bao.append("Có hai đợt đo trùng tên file, hãy chọn gói đo dùng cho báo cáo: "
                               f"{', '.join(rels)}.")
    with viec.khoa_ghi(thu_muc):
        viec.ghi_file(viec.duong(thu_muc, "trich", "nguon.json"),
                      {"tep": kq.tep, "so": state.ma, "bo_qua": kq.bo_qua,
                       "ung_vien": kq.ung_vien, "canh_bao": kq.canh_bao})
        h = ho_so.doc(thu_muc)
        viec.cap_nhat_vet(h)
        for key, found in kq.ung_vien.items():
            if (h.get("tep") or {}).get(key):
                continue
            if len(found) == 1:
                h["tep"][key] = found[0]
                viec.ghi_vet(h, f"tep.{key}", "cong_cu", found[0])
                kq.tu_dien[key] = found[0]
            elif found:
                kq.canh_bao.append(f"Có nhiều ứng viên cho tep.{key}, chưa chọn: "
                                   f"{', '.join(found)}.")
        if kq.tu_dien:
            ho_so.ghi(thu_muc, h)
    return kq
