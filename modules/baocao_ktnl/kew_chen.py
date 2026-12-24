"""Lấy kết quả KEW của dự án và chèn vào đúng vị trí trong báo cáo."""
from __future__ import annotations

import copy
import glob
import hashlib
import json
import os
import re
import shutil
import tempfile
import unicodedata

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.table import Table, _Cell
from docx.text.run import Run
from docxcompose.composer import Composer
from docxcompose.image import ImageWrapper

from modules.baocao_ktnl.ho_so import HoSoError, _chuan, duong_dan_trong, ghi_json
from modules.ktnl.docx_kit import (CONTENT_WIDTH_DXA, S_FIGURE_CAPTION, S_TABLE_CAPTION,
                                   DocBuilder, _cell_margins)
from modules.ktnl.vnnum import is_num, vn_num

KHOA = ("chapter4", "chapter5", "table6")
_TIEN_TO = {"chapter4": "chương 4 ", "chapter5": "chương 5 ", "table6": "bảng 6.3 "}
_CAPTION_TEXT = re.compile(r"^\s*(Bảng|Hình)\s*\d")
# đoạn không có style chú thích: sau số phải là dấu ngăn cách hoặc hết dòng
_CAPTION_SO = re.compile(r"^\s*(?:Bảng|Hình)\s*\d+(?:\.\d+)*(?!\.?\d)\s*(?:[.:\-–]|$)")
# chỉ cắt đầu chú thích khi có số hoặc dấu ngay sau "Bảng"/"Hình"
_CAPTION_HEAD = re.compile(
    r"^\s*(?:Bảng|Hình)(?:\s*(?:\d+|[A-Z]{1,2}(?=\.))(?:\s*\.\s*\d+)*\s*[.:\-–]?"
    r"|\s*(?:\.\s*\d+)*\s*[.:])\s*")


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def _tim(folder: str, ng) -> dict[str, str]:
    out = {}
    files = [f for f in os.listdir(folder)
             if f.lower().endswith(".docx") and not f.startswith("~$")
             and os.path.isfile(os.path.join(folder, f))]
    for key in KHOA:
        found = [os.path.join(folder, f) for f in files
                 if _nfc(f).startswith(_TIEN_TO[key]) or _nfc(f) == key + ".docx"]
        if not found:
            continue
        found.sort(key=os.path.getmtime, reverse=True)
        if len(found) > 1:
            ng.canh_bao.append(f"Có nhiều file kết quả KEW cho {key}, dùng file mới nhất: "
                               f"{os.path.basename(found[0])}.")
        out[key] = found[0]
    return out


def lay_ket_qua(ng) -> dict[str, str]:
    """Đường dẫn chapter4, chapter5, table6 có được."""
    tep = ng.ho_so.get("tep") or {}
    if tep.get("kew_ket_qua"):
        folder = duong_dan_trong(ng.thu_muc, tep["kew_ket_qua"])
        if not os.path.isdir(folder):
            ng.canh_bao.append(f"Không tìm thấy thư mục kết quả KEW '{tep['kew_ket_qua']}'.")
            return {}
        out = _tim(folder, ng)
        if not out:
            ng.canh_bao.append(f"Thư mục '{tep['kew_ket_qua']}' không có file kết quả KEW.")
        return out
    if not tep.get("kew"):
        return {}
    try:
        return _chay_pipeline(ng, duong_dan_trong(ng.thu_muc, tep["kew"]))
    except HoSoError:
        raise
    except Exception as exc:                        # noqa: BLE001 - KEW hỏng không chặn báo cáo
        ng.canh_bao.append(f"Không xử lý được file đo KEW: {exc}")
        return {}


def _chay_pipeline(ng, source: str) -> dict[str, str]:
    from modules.kew import pipeline

    if not os.path.isfile(source):
        ng.canh_bao.append("Không tìm thấy file đo KEW khai báo trong tep.kew.")
        return {}
    tt = ng.ho_so.get("thong_tin_chung") or {}
    name = pipeline.safe_project_name(tt.get("ten_ngan") or tt.get("ten"), os.path.basename(source))
    digest = hashlib.sha256()
    with open(source, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    key_run = {"bam": digest.hexdigest(), "ten": name}
    dest = duong_dan_trong(ng.thu_muc, "ra/kew")
    cached = _da_xu_ly(dest, key_run)
    if cached is not None:
        ng.canh_bao.extend(cached[1])
        return cached[0]
    work = tempfile.mkdtemp(prefix="kew_", dir=ng.tmp)
    clone = os.path.join(work, os.path.basename(source))
    shutil.copyfile(source, clone)          # pipeline xoá file đầu vào
    run_dir = os.path.join(work, "run")
    os.makedirs(run_dir, exist_ok=True)
    result = pipeline.run_pipeline(clone, run_dir, name)
    warnings = [f"KEW: {w}" for w in result.warnings]
    ng.canh_bao.extend(warnings)
    os.makedirs(dest, exist_ok=True)
    out = {}
    files = []
    for key, path in result.paths.items():
        if not os.path.isfile(path):
            continue
        target = os.path.join(dest, os.path.basename(path))
        shutil.copyfile(path, target)
        files.append(os.path.basename(target))
        if key in KHOA:
            out[key] = target
    ghi_json(os.path.join(dest, ".nguon.json"), {
        **key_run, "files": files, "canh_bao": warnings,
        "ket_qua": {k: os.path.basename(v) for k, v in out.items()}})
    return out


def _da_xu_ly(dest: str, key_run: dict) -> tuple[dict, list] | None:
    """Kết quả lần chạy trước của đúng file đo và tên dự án này; None nếu phải chạy lại."""
    try:
        with open(os.path.join(dest, ".nguon.json"), encoding="utf-8") as f:
            data = json.load(f)
        if any(data[k] != v for k, v in key_run.items()) or not all(
                os.path.isfile(os.path.join(dest, os.path.basename(n))) for n in data["files"]):
            return None
        return ({k: os.path.join(dest, os.path.basename(n)) for k, n in data["ket_qua"].items()},
                list(data["canh_bao"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


class _Chen(Composer):
    """Composer chỉ nhập phần thân: giữ nguyên section, header và bookmark của báo cáo."""

    def __init__(self, doc):
        super().__init__(doc)
        self.restart_numbering = False

    def fix_section_types(self, doc):
        pass

    def fix_header_and_footers(self, doc):
        pass

    def renumber_bookmarks(self):
        pass


def _doi_style_trung(src, dst) -> None:
    """Style nguồn trùng id nhưng khác tên với đích thì đổi id để không lẫn."""
    dst_ids = {s.get(qn("w:styleId")): _ten(s) for s in dst.styles.element.findall(qn("w:style"))}
    mapping = {}
    for s in src.styles.element.findall(qn("w:style")):
        sid = s.get(qn("w:styleId"))
        if sid in dst_ids and dst_ids[sid] != _ten(s):
            mapping[sid] = "kew_" + sid
    if not mapping:
        return
    for s in src.styles.element.findall(qn("w:style")):
        sid = s.get(qn("w:styleId"))
        if sid in mapping:
            s.set(qn("w:styleId"), mapping[sid])
    tags = [qn("w:" + t) for t in ("pStyle", "rStyle", "tblStyle", "basedOn", "next", "link")]
    roots = [src.styles.element, src.element]
    try:
        roots.append(src.part.numbering_part.element)
    except (KeyError, NotImplementedError):
        pass
    for root in roots:
        for el in root.iter(*tags):
            if el.get(qn("w:val")) in mapping:
                el.set(qn("w:val"), mapping[el.get(qn("w:val"))])


def _ten(style) -> str:
    name = style.find(qn("w:name"))
    return (name.get(qn("w:val")) if name is not None else "").lower()


def _chep_style_cha(src, dst) -> None:
    """Chép trước các style cha còn thiếu của những style phần thân dùng tới."""
    src_styles = {s.get(qn("w:styleId")): s for s in src.styles.element.findall(qn("w:style"))}
    dst_by_name = {_ten(s): s.get(qn("w:styleId"))
                   for s in dst.styles.element.findall(qn("w:style"))}
    used = {el.get(qn("w:val")) for el in src.element.body.iter(
        qn("w:pStyle"), qn("w:rStyle"), qn("w:tblStyle"))}

    def ensure(sid, depth=0):
        style = src_styles.get(sid)
        if style is None or depth > 20:
            return sid
        if _ten(style) in dst_by_name:
            return dst_by_name[_ten(style)]
        clone = copy.deepcopy(style)
        base = clone.find(qn("w:basedOn"))
        if base is not None:
            base.set(qn("w:val"), ensure(base.get(qn("w:val")), depth + 1))
        dst.styles.element.append(clone)
        dst_by_name[_ten(style)] = sid
        return sid

    for sid in used:
        style = src_styles.get(sid)
        base = style.find(qn("w:basedOn")) if style is not None else None
        if base is not None:
            ensure(base.get(qn("w:val")))


def _rong(el) -> bool:
    """Đoạn trống hoặc chỉ có ngắt trang."""
    if el.tag != qn("w:p"):
        return False
    if next(el.iter(qn("w:drawing"), qn("w:fldChar"), qn("w:fldSimple"), qn("w:pict"),
                    qn("w:object")), None) is not None:
        return False
    return not any((t.text or "").strip() for t in el.iter(qn("w:t")))


def _ngang(sect) -> bool:
    size = sect.find(qn("w:pgSz"))
    if size is None:
        return False
    w, h = size.get(qn("w:w")), size.get(qn("w:h"))
    return size.get(qn("w:orient")) == "landscape" or bool(w and h and int(w) > int(h))


def _lam_sach(src, ng) -> None:
    body = src.element.body
    if any(_ngang(s) for s in body.iter(qn("w:sectPr"))):
        msg = "Kết quả KEW có bảng khổ ngang được đưa về khổ dọc."
        if msg not in ng.canh_bao:
            ng.canh_bao.append(msg)
    for p in body.iter(qn("w:p")):
        sect = p.find(f"{qn('w:pPr')}/{qn('w:sectPr')}")
        if sect is not None:
            sect.getparent().remove(sect)
    for end in (0, -1):
        while True:
            items = [e for e in body.iterchildren() if e.tag != qn("w:sectPr")]
            if not items or not _rong(items[end]):
                break
            body.remove(items[end])


def _thu_vua_trang(tbl) -> None:
    """
    Bảng rộng hơn vùng in khổ dọc: chia lại bề rộng cột và hạ cỡ chữ còn 9 pt.

    Cột số (hẹp) giữ đủ chỗ cho bốn chữ số; phần còn lại chia cho cột chữ. Chữ và số
    trong bảng không đổi.
    """
    grid = tbl.find(qn("w:tblGrid"))
    cols = grid.findall(qn("w:gridCol")) if grid is not None else []
    old = [int(float(c.get(qn("w:w")) or 0)) for c in cols]
    total = sum(old)
    if total <= CONTENT_WIDTH_DXA * 1.02:
        return
    floor = [(620 if w >= 650 else 450) if w < 1000 else None for w in old]
    fixed = sum(f for f in floor if f)
    wide = sum(w for w, f in zip(old, floor) if f is None)
    if wide and fixed < CONTENT_WIDTH_DXA * 0.75:
        new = [f or int((CONTENT_WIDTH_DXA - fixed) * w / wide) for w, f in zip(old, floor)]
    else:
        new = [int(w * CONTENT_WIDTH_DXA / total) for w in old]
    for col, w in zip(cols, new):
        col.set(qn("w:w"), str(w))
    for tr in tbl.findall(qn("w:tr")):
        i = 0
        for tc in tr.findall(qn("w:tc")):
            span = tc.find(f"{qn('w:tcPr')}/{qn('w:gridSpan')}")
            n = int(span.get(qn("w:val"))) if span is not None else 1
            width = tc.find(f"{qn('w:tcPr')}/{qn('w:tcW')}")
            if width is not None:
                width.set(qn("w:w"), str(sum(new[i:i + n])))
                width.set(qn("w:type"), "dxa")
            i += n
    width = tbl.tblPr.find(qn("w:tblW"))
    if width is not None:
        width.set(qn("w:w"), str(sum(new)))
        width.set(qn("w:type"), "dxa")
    for run in tbl.iter(qn("w:r")):
        Run(run, None).font.size = Pt(9)
    _cell_margins(Table(tbl, None), 30, 30)
    old_mar = tbl.tblPr.findall(qn("w:tblInd"))
    for el in old_mar:
        el.getparent().remove(el)


def _chu(el) -> str:
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _co_hinh(el) -> bool:
    return next(el.iter(qn("w:drawing"), qn("w:pict")), None) is not None


def _la_chu_thich(el, caption_ids: dict) -> str | None:
    """'Bảng' hoặc 'Hình' nếu đoạn là chú thích của kết quả KEW."""
    if el.tag != qn("w:p") or _co_hinh(el):     # viết lại chú thích sẽ mất hình
        return None
    text = unicodedata.normalize("NFC", _chu(el))
    style = el.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
    sid = style.get(qn("w:val")) if style is not None else None
    m = _CAPTION_TEXT.match(text)
    if sid in caption_ids:
        if m:
            return m.group(1)
        return caption_ids[sid] if text.strip() else None
    if not _CAPTION_SO.match(text) or len(text) > 250:
        return None
    for other in (el.getprevious(), el.getnext()):
        if other is not None and (other.tag == qn("w:tbl")
                                  or next(other.iter(qn("w:drawing")), None) is not None):
            return m.group(1)
    return None


def _viet_chu_thich(b, el, kind: str) -> None:
    text = unicodedata.normalize("NFC", _chu(el))
    title = _CAPTION_HEAD.sub("", text, count=1).strip()
    write = DocBuilder.table_caption if kind == "Bảng" else DocBuilder.figure_caption
    new = write(b, title)
    el.addprevious(new._p)
    el.getparent().remove(el)


def chen(b, duong_dan: str, khoa: str, tieu_de_mac_dinh: str) -> bool:
    """Chèn thân của một file kết quả KEW tại vị trí đang ghi."""
    try:
        src = Document(duong_dan)
    except Exception as exc:                        # noqa: BLE001
        b.ng.canh_bao.append(f"Không mở được kết quả KEW '{os.path.basename(duong_dan)}': {exc}")
        return False
    b.end_landscape()
    _doi_style_trung(src, b.doc)
    _chep_style_cha(src, b.doc)
    _lam_sach(src, b.ng)

    composer = _Chen(b.doc)
    index = composer.append_index()
    before = len(b.doc.element.body)
    composer.insert(index, src)
    # ImageWrapper của docxcompose thiếu kích thước: ảnh trùng byte chèn sau đó sẽ lỗi
    for part in b.doc.part.package.image_parts:
        if isinstance(part._image, ImageWrapper):
            part._image = None
    body = b.doc.element.body
    added = list(body)[index:index + len(body) - before]
    if not added:
        return False
    b._pstyle_cache.clear()
    for el in added:
        if el.tag == qn("w:tbl"):
            _thu_vua_trang(el)

    heading_ids = {}
    for style in b.doc.styles.element.findall(qn("w:style")):
        m = re.match(r"^heading (\d)$", _ten(style))
        if m:
            heading_ids[style.get(qn("w:styleId"))] = int(m.group(1))
    heads = []
    for el in added:
        for p in el.iter(qn("w:p")):
            st = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
            if st is not None and st.get(qn("w:val")) in heading_ids:
                heads.append((st, heading_ids[st.get(qn("w:val"))]))
    if heads:
        low = min(level for _s, level in heads)
        for st, level in heads:
            st.set(qn("w:val"), b._pstyle_id(f"heading {min(9, level - low + 4)}"))

    caption_ids = {}
    for name, kind in ((S_TABLE_CAPTION, "Bảng"), (S_FIGURE_CAPTION, "Hình")):
        sid = b._pstyle_id(name)
        if isinstance(sid, str):
            caption_ids[sid] = kind
    if any(el.tag == qn("w:p") and _co_hinh(el)
           and _CAPTION_SO.match(unicodedata.normalize("NFC", _chu(el))) for el in added):
        b.ng.canh_bao.append(f"Kết quả KEW '{os.path.basename(duong_dan)}': có chú thích nằm cùng "
                             "đoạn với hình nên giữ nguyên số; hãy soát lại.")
    plan = [(el, kind) for el in added if (kind := _la_chu_thich(el, caption_ids))]
    if khoa == "table6" and not any(kind == "Bảng" for _e, kind in plan):
        table = next((el for el in added if el.tag == qn("w:tbl")), None)
        if table is not None:
            new = DocBuilder.table_caption(b, tieu_de_mac_dinh)
            table.addprevious(new._p)
    for el, kind in plan:
        _viet_chu_thich(b, el, kind)
    b._after_table = False
    b._closed_landscape = None
    if khoa == "chapter5":
        _dien_ton_that(b.ng, [Table(el, b.doc._body) for el in added if el.tag == qn("w:tbl")])
    return True


def _o_hang(tr) -> list[tuple[int, object]]:
    """(cột lưới, ô w:tc) của một hàng."""
    col = 0
    out = []
    for tc in tr.findall(qn("w:tc")):
        span = tc.find(f"{qn('w:tcPr')}/{qn('w:gridSpan')}")
        out.append((col, tc))
        col += int(span.get(qn("w:val"))) if span is not None else 1
    return out


def _ghi_o(cell, value: float) -> None:
    p = cell.paragraphs[0]
    for r in p.runs:
        r.text = ""
    run = p.runs[0] if p.runs else p.add_run()
    run.text = vn_num(value, 2)
    run.font.size = Pt(9)


def _ton_that(ng, row: dict) -> tuple[float | None, float | None]:
    """(TTKT, TTCT) kW của một máy biến áp; thiếu số thì None."""
    p0, pk, tai = row.get("p0_kw"), row.get("pk_kw"), row.get("tai_pct")
    beta = tai / 100 if is_num(tai) else None
    if beta is None and is_num(row.get("s_kva")) and row["s_kva"] > 0:
        same = [t for t in ng.ho_so.get("thiet_bi") or []
                if isinstance(t, dict) and _chuan(t.get("ten")) == _chuan(row.get("ten"))]
        if len(same) == 1:
            p, pf = same[0].get("p_do_kw"), same[0].get("cosphi")
            if is_num(p) and is_num(pf) and 0 < pf <= 1:
                beta = p / (pf * row["s_kva"])
    return (p0 if is_num(p0) else None,
            pk * beta ** 2 if is_num(pk) and beta is not None else None)


def _dien_ton_that(ng, tables) -> None:
    """Điền ô TTKT, TTCT còn trống của bảng tổn thất KEW theo máy biến áp trong hồ sơ."""
    may = [m for m in ng.ho_so.get("may_bien_ap") or [] if isinstance(m, dict)]
    for table in tables:
        trs = table._tbl.findall(qn("w:tr"))
        cot: dict = {}
        head = None
        for n, tr in enumerate(trs[:4]):
            chu = {col: " ".join(unicodedata.normalize("NFC", _chu(tc)).split()).casefold()
                   for col, tc in _o_hang(tr)}
            found = {key: (col, text) for col, text in chu.items() for key in ("ttkt", "ttct")
                     if re.match(rf"{key}(?!\w)", text)}
            if len(found) == 2:
                head, cot = n, found
                cot["ten"] = next(((c, t) for c, t in chu.items()
                                   if t in ("mba", "máy biến áp", "tên mba", "tên thiết bị")),
                                  (1, ""))
                cot["tong"] = next(((c, t) for c, t in chu.items() if t.startswith(("∑tt", "tổng tt"))),
                                   None)
                break
        if head is None:
            continue
        hang = []
        for tr in trs[head + 1:]:
            o = dict(_o_hang(tr))
            ten = o.get(cot["ten"][0])
            if ten is not None and _chuan(_chu(ten)):
                hang.append((_chuan(_chu(ten)), o))
        # cột ghi đơn vị khác kW thì không điền
        dung = {}
        for key in ("ttkt", "ttct", "tong"):
            if cot.get(key):
                unit = re.search(r"\(([^)]*)\)", cot[key][1])
                if not unit or unit.group(1).strip() == "kw":
                    dung[key] = cot[key][0]
        for ten, o in hang:
            found = [m for m in may if _chuan(m.get("ten")) == ten]
            goc = _chu(o[cot["ten"][0]]).strip()
            if len(found) != 1 or sum(t == ten for t, _o in hang) != 1:
                ng.them_thieu("may_bien_ap", f"thông số máy biến áp khớp tên '{goc}' để tính tổn "
                                             "thất", "5.1.1")
                continue
            values = dict(zip(("ttkt", "ttct"), _ton_that(ng, found[0])))
            if None not in values.values():
                values["tong"] = values["ttkt"] + values["ttct"]
            if None in (values["ttkt"], values["ttct"]):
                ng.them_thieu("may_bien_ap", f"P0, Pk, hệ số tải của máy biến áp '{goc}'", "5.1.1")
            for key, col in dung.items():
                value = values.get(key)
                if value is None or col not in o:
                    continue
                if _chu(o[col]).strip() in ("", "-", "—"):
                    _ghi_o(_Cell(o[col], table), value)
