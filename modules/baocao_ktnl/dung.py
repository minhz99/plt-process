"""Bộ dựng một tài liệu cho cả báo cáo, gom phần còn thiếu và bản chữ thay thế."""
from __future__ import annotations

import dataclasses
import datetime
import itertools
import os
import re
from dataclasses import dataclass, field

from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from modules.baocao_ktnl import mau_cau
from modules.baocao_ktnl.ho_so import HoSoError, duong_dan_trong
from modules.ktnl import narrative, review
from modules.ktnl.docx_kit import (BASE_DOCX, C, PAGE_PORTRAIT, WIDE_TABLE_COLS, DocBuilder,
                                   TableSpec, _el)

_GIU_CHO = re.compile(r"(\[Cần bổ sung: [^\]]+\])")
# bảng dọc tới ngần này hàng (kể cả tiêu đề) đi trọn sang trang sau, không bị cắt
MAX_HANG_GIU = 12
# chỗ xuống dòng của đơn vị dài ở tiêu đề cột hẹp: "(TOE/" rồi "nghìn lượt)"
_NGAT_DON_VI = re.compile(r"(?<=/)(?=(?:nghìn [^()]+|lượt)\))")


@dataclass
class Thieu:
    khoa: str
    nhan: str
    vi_tri: str


@dataclass
class NguCanh:
    thu_muc: str
    ho_so: dict
    nganh: str | None
    ngay: datetime.date
    dlnl: object = None
    gp: object = None
    gp_matches: dict = field(default_factory=dict)
    kew: dict = field(default_factory=dict)
    can_bang: object = None
    dinh_muc: list = field(default_factory=list)
    tmp: str = ""
    canh_bao: list = field(default_factory=list)
    thieu: list = field(default_factory=list)
    so_lieu: dict = field(default_factory=dict)
    tien_trinh: object = None

    def them_thieu(self, khoa: str, nhan: str, vi_tri: str) -> None:
        if not any(t.khoa == khoa and t.vi_tri == vi_tri for t in self.thieu):
            self.thieu.append(Thieu(khoa, nhan, vi_tri))


class DuyetChung(review.Review):
    """Một Review cho cả báo cáo: `_build_gp` gọi finish() giữa chừng nên finish bỏ qua."""

    def __init__(self, edits: dict, loc: mau_cau.LocTu | None = None):
        super().__init__(edits)
        self.loc = loc if loc is not None and loc.nganh in mau_cau.NGANH_DOI_TU else None

    def finish(self) -> None:
        pass

    def ket_thuc(self) -> None:
        super().finish()

    def add(self, sid: str, **kwargs) -> dict:
        # bản nháp phải là chữ đã lọc, không thì lưu lại sẽ thành chữ người dùng được giữ
        if self.loc is not None:
            for key in ("group", "title", "text"):
                kwargs[key] = self.loc(kwargs[key])
        n = len(self.warnings)
        edit = super().add(sid, **kwargs)
        # chỉ chữ AI viết mới mang sig
        if len(self.warnings) > n and "sig" in (self.edits.get(sid) or {}):
            self.warnings[-1] = (f"Mục '{kwargs.get('title')}': số liệu đã đổi sau khi AI viết, "
                                 "đang dùng chữ mặc định; chạy lại lệnh viet.")
        return edit


class BaoCaoBuilder(DocBuilder):
    """DocBuilder có lọc từ theo ngành, giữ chỗ và chỗ đặt hình."""

    def __init__(self, ng: NguCanh, rv: DuyetChung, loc: mau_cau.LocTu,
                 base_path: str = BASE_DOCX):
        super().__init__(0, base_path)
        self.ng, self.rv, self.loc = ng, rv, loc
        self._khong_loc = False
        self._n_anh = 0

    def _l(self, text):
        return text if self._khong_loc or not isinstance(text, str) else self.loc(text)

    # ── ghi đè để lọc từ ──
    def para(self, text: str = "", *args, **kwargs):
        return super().para(self._l(text), *args, **kwargs)

    def rich_para(self, runs, *args, **kwargs):
        return super().rich_para([(self._l(t), k) for t, k in runs], *args, **kwargs)

    def heading(self, text: str, level: int = 2, numbered_text: str | None = None):
        return super().heading(self._l(text), level, numbered_text)

    def note(self, text: str, *, label: str = "Nhận xét:"):
        return super().note(self._l(text), label=label)

    def table_caption(self, title: str, cached: str | None = None):
        return super().table_caption(self._l(title), cached)

    def figure_caption(self, title: str, cached: str | None = None):
        return super().figure_caption(self._l(title), cached)

    def _placeholder_in(self, cell, text: str):
        return super()._placeholder_in(cell, self._l(text))

    def table(self, spec: TableSpec, **kwargs):
        def cell(c):
            c = C.of(c)
            return dataclasses.replace(c, t=self._l(c.t))
        copy = dataclasses.replace(
            spec, header=[[dataclasses.replace(c, t=_NGAT_DON_VI.sub("\n", c.t))
                           for c in map(cell, r)] for r in spec.header],
            rows=[[cell(c) for c in r] for r in spec.rows], caption=self._l(spec.caption))
        self._tach_bang()           # trước chú thích
        ngang = copy.landscape if copy.landscape is not None \
            else copy.grid_cols() >= WIDE_TABLE_COLS
        ngang = ngang or self._landscape
        t = super().table(copy, **kwargs)
        if t is not None:
            if not ngang:
                self._giu_bang(t)
            for node in t._tbl.iter():
                if node.tag.endswith("}t") and node.text and "[Cần bổ sung" in node.text:
                    Run(node.getparent(), None).font.highlight_color = 7  # vàng
        return t

    def _figure_box(self):
        self._tach_bang()
        return super()._figure_box()

    def _tach_bang(self) -> None:
        """Hai bảng sát nhau bị nhập làm một: chêm một đoạn trống cỡ nhỏ."""
        body = [el for el in self.doc.element.body.iterchildren() if el.tag != qn("w:sectPr")]
        if body and body[-1].tag == qn("w:tbl"):
            p = self.doc.add_paragraph()
            fmt = p.paragraph_format
            fmt.space_before = fmt.space_after = 0
            fmt.line_spacing = 1.0
            mark = p._p.get_or_add_pPr().makeelement(qn("w:rPr"))
            size = mark.makeelement(qn("w:sz"))
            size.set(qn("w:val"), "4")
            mark.append(size)
            p._p.pPr.append(mark)

    def _giu_bang(self, t) -> None:
        """
        Bảng ngắn: giữ các hàng với nhau và bỏ hàng tiêu đề lặp.

        LibreOffice làm mất các hàng dữ liệu khi cuối trang chỉ đủ chỗ cho hàng tiêu đề.
        """
        rows = t._tbl.findall(qn("w:tr"))
        if len(rows) > MAX_HANG_GIU:
            return
        for head in list(t._tbl.iter(qn("w:tblHeader"))):
            head.getparent().remove(head)
        for tr in rows[:-1]:
            for p in tr.iter(qn("w:p")):
                Paragraph(p, None).paragraph_format.keep_with_next = True

    # ── khối riêng của báo cáo ──
    def mo_chuong(self, so: int, tieu_de: str):
        self.end_landscape()
        self.chapter = so
        self._after_table = False
        p = self.doc.add_paragraph()
        self._set_pstyle(p, "heading 1", "Normal")
        r = p.add_run(f"CHƯƠNG {so}")
        r.add_break()
        p.add_run(self._l(tieu_de))
        fmt = p.paragraph_format
        fmt.page_break_before = True
        fmt.keep_with_next = True
        num = p._p.get_or_add_pPr().get_or_add_numPr()
        num.get_or_add_numId().val = 0
        return p

    def giu_cho(self, nhan: str, khoa: str, vi_tri: str):
        self.ng.them_thieu(khoa, nhan, vi_tri)
        return self.placeholder(f"Cần bổ sung: {nhan}")

    def oc(self, value, khoa: str, nhan: str, vi_tri: str) -> str:
        """Chữ của một ô bảng; trống thì giữ chỗ."""
        if value is None or value == "":
            self.ng.them_thieu(khoa, nhan, vi_tri)
            return mau_cau.giu(nhan)
        return str(value)

    def muc(self, id_muc: str, *, khoa: dict | None = None, vi_tri: str = "",
            facts: list[str] | None = None, **gia_tri):
        """
        In một mục văn bản: bản chữ của người dùng nếu có, không thì câu mẫu.

        khoa: tên token -> khoá hồ sơ, dùng cho danh sách thiếu.
        """
        muc = mau_cau.MUC[id_muc]
        text, missing = mau_cau.dien(id_muc, self.ng.nganh, gia_tri)
        text = self._l(text)
        facts = [f"{k} = {v}" for k, v in gia_tri.items()
                 if v not in (None, "") and any(ch.isdigit() for ch in str(v))] + list(facts or [])
        edit = self.rv.add(id_muc, group=muc.nhom, title=muc.tieu_de, text=text, facts=facts,
                           source="mau")
        new = edit.get("text")
        if new is not None:
            blocks, warnings = review.text_to_blocks(new)
            self.rv.warnings.extend(f"{muc.tieu_de}: {w}" for w in warnings)
            self._khong_loc = True
            try:
                narrative.write_blocks(self, blocks)
            finally:
                self._khong_loc = False
            return
        for key in missing:
            self.ng.them_thieu((khoa or {}).get(key, f"{id_muc}.{key}"),
                               mau_cau.NHAN.get(key, key), vi_tri or id_muc)
        for found in _GIU_CHO.findall(mau_cau.MUC[id_muc].mau["*"]):
            self.ng.them_thieu(id_muc, found[len("[Cần bổ sung: "):-1], vi_tri or id_muc)
        for block in text.split("\n\n"):
            # chỉ dòng bắt đầu bằng "- " mới là gạch đầu dòng, dòng khác giữ nguyên chữ
            for is_bullet, group in itertools.groupby(block.split("\n"),
                                                      key=lambda s: s.startswith("- ")):
                if is_bullet:
                    self.bullets([line[2:] for line in group])
                    continue
                parts = [p for p in _GIU_CHO.split("\n".join(group)) if p]
                if not parts:
                    continue
                if len(parts) == 1 and not _GIU_CHO.fullmatch(parts[0]):
                    self.para(parts[0])
                else:
                    self.rich_para([(p, "h" if _GIU_CHO.fullmatch(p) else "") for p in parts],
                                   style="Đoạn văn")
                self._after_table = False

    # ── ảnh ──
    def anh_cua(self, id_cho: str) -> list[tuple[str, str]]:
        """(đường dẫn ảnh đã chuẩn bị, chú thích) của một chỗ đặt hình."""
        rows = [(a.get("thu_tu") if a.get("thu_tu") is not None else float("inf"), i, a)
                for i, a in enumerate(self.ng.ho_so.get("anh") or []) if a.get("muc") == id_cho]
        out = []
        for _order, _i, a in sorted(rows, key=lambda r: r[:2]):
            path = self._chuan_bi_anh(a.get("file"), a.get("xoay"))
            if path:
                out.append((path, a.get("chu_thich") or ""))
        return out

    def _chuan_bi_anh(self, rel: str, xoay=None) -> str | None:
        from PIL import Image, ImageOps

        def warn(reason):
            msg = f"Bỏ qua ảnh '{rel}': {reason}."
            if msg not in self.ng.canh_bao:
                self.ng.canh_bao.append(msg)

        if os.path.splitext(str(rel))[1].lower() not in (".png", ".jpg", ".jpeg"):
            warn("chỉ nhận png, jpg, jpeg")
            return None
        try:
            full = duong_dan_trong(self.ng.thu_muc, rel)
            with Image.open(full) as im:
                if im.format not in ("PNG", "JPEG", "MPO"):
                    warn("nội dung không phải PNG hoặc JPEG")
                    return None
                fmt = "PNG" if im.format == "PNG" else "JPEG"
                out = ImageOps.exif_transpose(im)
                if xoay in (90, 180, 270):          # theo chiều kim đồng hồ, sau EXIF
                    out = out.rotate(-xoay, expand=True)
                out.thumbnail((1600, 1600))
                if fmt == "JPEG" and out.mode not in ("RGB", "L"):
                    out = out.convert("RGB")
                self._n_anh += 1
                dest = os.path.join(self.ng.tmp, f"anh_{self._n_anh}.{'png' if fmt == 'PNG' else 'jpg'}")
                out.save(dest, fmt)
            return dest
        except (HoSoError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            warn(str(exc) if isinstance(exc, HoSoError) else "không mở được file")
            return None

    def hinh_cho(self, id_cho: str, chu_thich_mac_dinh: str | None = None) -> bool:
        cho = mau_cau.CHO_HINH[id_cho]
        caption = chu_thich_mac_dinh or cho.tieu_de
        images = self.anh_cua(id_cho)
        for path, text in images:
            self._khong_loc = bool(text)
            try:
                self._hinh(path, text or caption)
            finally:
                self._khong_loc = False
        if not images and cho.bat_buoc:
            self.giu_cho(f"ảnh {cho.tieu_de[:1].lower()}{cho.tieu_de[1:]}", f"anh.{id_cho}",
                         cho.vi_tri)
        return bool(images)

    def _hinh(self, path: str, caption: str):
        from PIL import Image

        with Image.open(path) as im:
            ratio = im.height / max(1, im.width)
        if ratio <= 1.2:
            self.figure([path], caption)
            return
        # ảnh đứng: giới hạn chiều cao để không tràn trang
        cell = self._figure_box()
        cell.paragraphs[0].add_run().add_picture(path, height=Cm(17))
        self.figure_caption(caption)

    def anh_giua(self, path: str, *, rong: float = 15.0, cao: float = 17.0):
        """Ảnh canh giữa, không chú thích (bìa, chứng chỉ)."""
        from PIL import Image

        with Image.open(path) as im:
            ratio = im.height / max(1, im.width)
        p = self.doc.add_paragraph()
        p.alignment = 1
        width = min(rong, cao / ratio)
        p.add_run().add_picture(path, width=Cm(width))

    def ngat_phan(self):
        self.end_landscape()
        self._close_section(PAGE_PORTRAIT)
        self._after_table = False
