# -*- coding: utf-8 -*-
"""
Hạ tầng dựng Word cho báo cáo KTNL.

Mọi nội dung được dựng bằng python-docx trên nền `static/ktnl-template/base.docx`
(giữ nguyên style, font và khổ trang của báo cáo mẫu). Caption dùng trường SEQ
theo từng chương nên số bảng/hình tự cập nhật khi Word cập nhật trường.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt
from docx.table import Table, _Cell

from modules.ktnl.vnnum import MISSING, is_num, norm_text, vn_num

# ── Hằng số hình thức, lấy từ báo cáo mẫu ──
BASE_DOCX = os.path.join("static", "ktnl-template", "base.docx")

CONTENT_WIDTH_CM = 16.64          # 11907 - 1526 - 950
CONTENT_WIDTH_CM_LANDSCAPE = 26.92  # 16840 - 862 - 720 dxa
FIG_WIDTH_SINGLE_CM = 15.5
FIG_WIDTH_PAIR_CM = 7.9
HEADER_SHADE = "D9D9D9"

# Cỡ chữ trong mọi bảng số liệu. Bảng dùng để chứa ảnh (bảng ảo) không áp dụng.
CELL_FONT_PT = 12.0

# Bảng từ ngần này cột trở lên mới tự chuyển sang trang ngang. Với cỡ chữ 12 và
# lề trong ô đã thu hẹp, bảng 9 cột vẫn vừa trang dọc nên ngưỡng đặt cao hơn;
# bảng nào cần trang ngang thì đặt TableSpec.landscape = True.
WIDE_TABLE_COLS = 11
GROUP_SHADE = "F2F2F2"

S_BODY = "Đoạn văn"
S_REMARK = "Đoạn văn nhận xét"
S_TABLE_CAPTION = "caption"
S_FIGURE_CAPTION = "Danh mục hình"
S_CELL = "Chu trong bang"
S_CELL_IMG = "Hinh-trong-bang"
S_TABLE = "Table Grid"
S_SUBHEAD = "Đoạn văn"           # mục con a./b./c. của giải pháp: gạch chân, không phải Heading
S_AFTER_TABLE = "Đoạn văn dưới bảng"
LANDSCAPE_ROW_DXA = 482          # 0,85 cm, hàng dữ liệu của bảng trang ngang


# ══════════════════════ XML trợ giúp ══════════════════════

def _el(tag: str, **attrs):
    """Tạo một phần tử XML trong không gian tên w."""
    from docx.oxml import OxmlElement
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn("w:" + k), str(v))
    return e


def _runs_field(paragraph, instr: str, cached: str = "1"):
    """
    Chèn một trường Word (SEQ, REF, TOC...) vào đoạn văn dưới dạng ba run.

    Args:
        paragraph: Đoạn văn đích.
        instr: Nội dung lệnh của trường, ví dụ ' SEQ Bảng_5. \\* ARABIC '.
        cached: Giá trị hiển thị tạm trước khi Word cập nhật trường.
    """
    r1 = paragraph.add_run()
    r1._r.append(_el("w:fldChar", fldCharType="begin"))
    r2 = paragraph.add_run()
    it = _el("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = instr
    r2._r.append(it)
    r3 = paragraph.add_run()
    r3._r.append(_el("w:fldChar", fldCharType="separate"))
    r4 = paragraph.add_run(cached)
    r4._r.insert(0, _el("w:rPr"))
    r4._r[0].append(_el("w:noProof"))
    r5 = paragraph.add_run()
    r5._r.append(_el("w:fldChar", fldCharType="end"))


def _shade(cell: _Cell, hexcolor: str):
    """Tô nền một ô bảng."""
    _set_tc_pr_child(
        cell._tc.get_or_add_tcPr(),
        _el("w:shd", val="clear", color="auto", fill=hexcolor),
    )


def _no_split(row):
    """Không cho một hàng bị tách sang hai trang."""
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(_el("w:cantSplit", val="true"))


# Thứ tự phần tử con của w:tblPr theo schema CT_TblPr (ECMA-376 §17.4.60)
TBL_PR_ORDER = (
    "w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual",
    "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc",
    "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout",
    "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange",
)
_TBL_PR_RANK = {qn(t): i for i, t in enumerate(TBL_PR_ORDER)}


def _set_ordered_child(parent, el, rank: dict, what: str):
    """
    Xoá mọi con cùng tag với `el` trong `parent`, rồi chèn `el` vào trước con đầu tiên có
    rank lớn hơn; không có thì append. Con có tag lạ (không có trong rank) thì bỏ qua,
    không dùng làm mốc.

    Raises:
        ValueError: tag của `el` không có trong `rank` (kiểm tra TRƯỚC khi xoá gì).
    """
    if el.tag not in rank:
        raise ValueError(f"Tag không thuộc {what}: {el.tag}")
    for old in parent.findall(el.tag):
        parent.remove(old)
    el_rank = rank[el.tag]
    for child in parent:
        r = rank.get(child.tag)
        if r is not None and r > el_rank:
            child.addprevious(el)
            return el
    parent.append(el)
    return el


def _set_tbl_pr_child(tbl_pr, el):
    """
    Đặt một phần tử con của w:tblPr: xoá mọi phần tử cùng tag rồi chèn `el` đúng vị trí
    theo TBL_PR_ORDER, để Word mở tài liệu không báo lỗi.

    Raises:
        ValueError: tag của `el` không thuộc TBL_PR_ORDER.
    """
    return _set_ordered_child(tbl_pr, el, _TBL_PR_RANK, "w:tblPr")


# Thứ tự phần tử con của w:tcPr theo schema CT_TcPr (ECMA-376 §17.4.70)
TC_PR_ORDER = (
    "w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders",
    "w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign",
    "w:hideMark", "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge", "w:tcPrChange",
)
_TC_PR_RANK = {qn(t): i for i, t in enumerate(TC_PR_ORDER)}


def _set_tc_pr_child(tc_pr, el):
    """
    Đặt một phần tử con của w:tcPr: xoá mọi phần tử cùng tag rồi chèn `el` đúng vị trí
    theo TC_PR_ORDER, để Word mở tài liệu không báo lỗi.

    Raises:
        ValueError: tag của `el` không thuộc TC_PR_ORDER.
    """
    return _set_ordered_child(tc_pr, el, _TC_PR_RANK, "w:tcPr")


def _cell_margins(table: Table, left: int = 30, right: int = 30):
    """Thu hẹp lề trong ô để số nhiều chữ số có thêm chỗ."""
    tbl_pr = table._tbl.tblPr
    mar = _el("w:tblCellMar")
    for tag, w in (("w:top", 20), ("w:left", left), ("w:bottom", 20), ("w:right", right)):
        mar.append(_el(tag, w=w, type="dxa"))
    _set_tbl_pr_child(tbl_pr, mar)


def _min_height(row, dxa: int):
    """Đặt chiều cao tối thiểu cho một hàng."""
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(_el("w:trHeight", val=dxa, hRule="atLeast"))


def _repeat_header(row):
    """Đánh dấu một hàng là hàng tiêu đề lặp lại ở mỗi trang."""
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(_el("w:tblHeader", val="true"))


def _vcenter(cell: _Cell):
    """Căn giữa theo chiều dọc trong ô."""
    _set_tc_pr_child(cell._tc.get_or_add_tcPr(), _el("w:vAlign", val="center"))


CONTENT_WIDTH_DXA = 9431          # 11907 - 1526 - 950
CONTENT_WIDTH_DXA_LANDSCAPE = 15258   # 16840 - 862 - 720

# Khổ trang dọc và ngang, lấy đúng thông số của báo cáo mẫu.
PAGE_PORTRAIT = dict(w=11907, h=16840, orient=None,
                     top=864, right=950, bottom=720, left=1526,
                     header=864, footer=720)
PAGE_LANDSCAPE = dict(w=16840, h=11907, orient="landscape",
                      top=1644, right=720, bottom=720, left=862,
                      header=1298, footer=720)   # header 2,29 cm; lề trên = header + ~1 dòng


def _sect_pr(page: dict):
    """Dựng phần tử sectPr cho một khổ trang."""
    sect = _el("w:sectPr")
    pg = _el("w:pgSz", w=page["w"], h=page["h"], code=9)
    if page["orient"]:
        pg.set(qn("w:orient"), page["orient"])
    sect.append(pg)
    sect.append(_el("w:pgMar", top=page["top"], right=page["right"],
                    bottom=page["bottom"], left=page["left"],
                    header=page["header"], footer=page["footer"], gutter=0))
    sect.append(_el("w:cols", space=708))
    sect.append(_el("w:docGrid", linePitch=360))
    return sect


def _table_fixed_width(table: Table, total_dxa: int = CONTENT_WIDTH_DXA):
    """
    Đặt bảng theo bề rộng cố định bằng vùng nội dung.

    Phải dùng bố cục cố định thì Word mới tôn trọng bề rộng từng cột đã khai báo;
    nếu để tự co giãn, cột chứa văn bản dài sẽ bị bóp lại rất hẹp.
    """
    tbl_pr = table._tbl.tblPr
    _set_tbl_pr_child(tbl_pr, _el("w:tblW", w=total_dxa, type="dxa"))
    _set_tbl_pr_child(tbl_pr, _el("w:tblLayout", type="fixed"))


def _set_grid(table: Table, widths_dxa: list[int]):
    """Ghi bề rộng từng cột vào lưới bảng."""
    grid = table._tbl.find(qn("w:tblGrid"))
    if grid is None:
        return
    for i, col in enumerate(grid.findall(qn("w:gridCol"))):
        if i < len(widths_dxa):
            col.set(qn("w:w"), str(widths_dxa[i]))


def _borderless(table: Table):
    """Bỏ mọi đường viền của bảng (w:tblBorders với các cạnh đều nil)."""
    tbl_pr = table._tbl.tblPr
    borders = _el("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_el("w:" + side, val="nil"))
    _set_tbl_pr_child(tbl_pr, borders)


_STYLE_MISSING = object()      # tên style không tồn tại trong tài liệu
_STYLE_UNRESOLVED = object()   # người gọi chưa tra style id


def _set_cell_text(cell: _Cell, text: str, *, bold=False, italic=False,
                   align=WD_ALIGN_PARAGRAPH.CENTER, style=S_CELL, size_pt=None,
                   style_id=_STYLE_UNRESOLVED):
    """Ghi nội dung vào một ô bảng theo style chuẩn của báo cáo."""
    cell.text = ""
    p = cell.paragraphs[0]
    if style_id is _STYLE_UNRESOLVED:
        try:
            p.style = style
        except KeyError:
            pass
    elif style_id is not _STYLE_MISSING:
        p._p.style = style_id
    p.alignment = align
    lines = str(text).split("\n")
    for i, line in enumerate(lines):
        if i:
            p.add_run().add_break()
        r = p.add_run(line)
        r.bold = bold
        r.italic = italic
        if size_pt:
            r.font.size = Pt(size_pt)
    _vcenter(cell)


# ══════════════════════ Đặc tả bảng ══════════════════════

@dataclass
class C:
    """Một ô trong bảng: nội dung, số cột/hàng gộp và cách trình bày."""
    t: str = ""
    cs: int = 1                 # colspan
    rs: int = 1                 # rowspan
    bold: bool = False
    italic: bool = False
    align: str = "center"       # center | left | right
    shade: str | None = None

    @staticmethod
    def of(v) -> "C":
        """Chuyển một giá trị bất kỳ thành ô."""
        return v if isinstance(v, C) else C(t="" if v is None else str(v))


_ALIGN = {
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


@dataclass
class TableSpec:
    """
    Đặc tả một bảng cần dựng.

    Attributes:
        header: Các hàng tiêu đề; mỗi hàng là danh sách ô (có thể gộp cột/hàng).
        rows: Các hàng dữ liệu.
        ncols: Số cột của lưới; để None thì tự suy từ hàng tiêu đề.
        widths: Trọng số bề rộng từng cột; để None thì chia đều.
        caption: Tiêu đề bảng (không gồm chữ "Bảng N.").
    """
    header: list[list] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    ncols: int | None = None
    widths: Sequence[float] | None = None
    caption: str = ""
    landscape: bool | None = None     # None: tự quyết theo số cột

    def grid_cols(self) -> int:
        """Số cột của lưới bảng."""
        if self.ncols:
            return self.ncols
        best = 0
        for hr in self.header:
            best = max(best, sum(C.of(c).cs for c in hr))
        for r in self.rows:
            best = max(best, sum(C.of(c).cs for c in r))
        return best


# ══════════════════════ Bộ dựng tài liệu ══════════════════════

class DocBuilder:
    """
    Bộ dựng một phần báo cáo Word.

    Giữ số chương để sinh trường SEQ đúng dãy đánh số, và đếm số caption đã
    sinh để bước lắp ghép biết chương nào thực sự có bảng/hình.
    """

    def __init__(self, chapter: int, base_path: str = BASE_DOCX):
        self.chapter = int(chapter)
        self.doc = Document(base_path)
        self.n_tables = 0
        self.n_figures = 0
        self._bookmark_id = 9000
        self._landscape = False
        self._after_table = False      # đoạn chữ kế tiếp nằm ngay dưới một bảng số liệu
        self._closed_landscape = None  # (đoạn, sectPr, đoạn do ta thêm) của phần ngang vừa đóng
        self._reopened = False         # vừa mở lại phần ngang, chưa chèn bảng nào
        # đếm caption theo từng chương để ghi sẵn số vào trường SEQ: file mở ra
        # đã đúng số thứ tự trong phần này, F9 chỉ cần khi ghép vào báo cáo lớn
        self._seq: dict[tuple[str, int], int] = {}
        # cache style id đoạn văn theo tên (DocBuilder không thêm/sửa style khi dựng)
        self._pstyle_cache: dict[str, object] = {}

    def _pstyle_id(self, name: str):
        if name in self._pstyle_cache:
            return self._pstyle_cache[name]
        try:
            sid = self.doc.part.get_style_id(name, WD_STYLE_TYPE.PARAGRAPH)
        except KeyError:
            sid = _STYLE_MISSING
        self._pstyle_cache[name] = sid
        return sid

    def _set_pstyle(self, p, name: str, fallback: str | None):
        sid = self._pstyle_id(name)
        if sid is _STYLE_MISSING:
            if fallback is None:
                return
            sid = self._pstyle_id(fallback)
            if sid is _STYLE_MISSING:
                raise KeyError(f"no style with name '{fallback}'")
        p._p.style = sid

    # ── khổ trang ──
    @property
    def content_width_dxa(self) -> int:
        """Bề rộng vùng nội dung hiện tại, theo đơn vị dxa."""
        return CONTENT_WIDTH_DXA_LANDSCAPE if self._landscape else CONTENT_WIDTH_DXA

    def _close_section(self, page: dict):
        """Kết thúc phần hiện tại bằng một sectPr gắn vào đoạn văn cuối cùng."""
        body = self.doc.element.body
        children = [el for el in body.iterchildren() if el.tag != qn("w:sectPr")]
        last = children[-1] if children else None
        reuse = last is not None and last.tag == qn("w:p")
        if reuse:
            p_pr_existing = last.find(qn("w:pPr"))
            # đoạn đã mang dấu ngắt phần của lần trước thì không dùng lại,
            # nếu không phần vừa mở sẽ bị ghi đè
            if p_pr_existing is not None and p_pr_existing.find(qn("w:sectPr")) is not None:
                reuse = False
        if not reuse:
            # sectPr chỉ gắn được vào đoạn văn, nên thêm một đoạn trống làm mốc
            last = self.doc.add_paragraph()._p
        p_pr = last.find(qn("w:pPr"))
        if p_pr is None:
            p_pr = _el("w:pPr")
            last.insert(0, p_pr)
        sect = _sect_pr(page)
        p_pr.append(sect)
        return last, sect, not reuse

    def _reopen_landscape(self) -> bool:
        """
        Nối tiếp phần ngang vừa đóng nếu phần dọc sau nó chưa có nội dung (chỉ đoạn
        trống hoặc chú thích bảng), tránh sinh ra một trang dọc trắng.
        """
        if self._closed_landscape is None:
            return False
        para, sect, added = self._closed_landscape
        caption = self._pstyle_id(S_TABLE_CAPTION)
        for el in para.itersiblings():
            if el.tag == qn("w:sectPr"):
                continue
            if el.tag != qn("w:p") or el.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None:
                return False
            style = el.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
            if style is not None and style.get(qn("w:val")) == caption:
                continue
            if any((t.text or "").strip() for t in el.iter(qn("w:t"))) \
                    or next(el.iter(qn("w:drawing"), qn("w:fldChar")), None) is not None:
                return False
        sect.getparent().remove(sect)
        if added:
            para.getparent().remove(para)
        self._closed_landscape = None
        return True

    def begin_landscape(self):
        """Chuyển sang trang ngang cho phần nội dung tiếp theo."""
        if self._landscape:
            return
        if self._reopen_landscape():
            self._reopened = True
        else:
            self._close_section(PAGE_PORTRAIT)
        self._landscape = True

    def end_landscape(self):
        """Kết thúc phần trang ngang và quay lại trang dọc."""
        if not self._landscape:
            return
        self._closed_landscape = self._close_section(PAGE_LANDSCAPE)
        self._landscape = False

    # ── đoạn văn ──
    def _body_style(self, style: str, text) -> str:
        """Đổi style đoạn chữ đầu tiên nằm dưới bảng số liệu sang 'Đoạn văn dưới bảng'."""
        if not self._after_table or not str(text).strip():
            return style
        self._after_table = False
        if style in (S_BODY, S_REMARK) and self._pstyle_id(S_AFTER_TABLE) is not _STYLE_MISSING:
            return S_AFTER_TABLE
        return style

    def para(self, text: str = "", style: str = S_BODY, *, bold=False, italic=False,
             align=None, underline=False, highlight=False):
        """Thêm một đoạn văn. highlight=True tô nền vàng để người dùng rà soát."""
        used = self._body_style(style, text)
        # style nhận xét in nghiêng sẵn: đổi style thì phải đặt nghiêng lên chữ
        italic = italic or (style == S_REMARK and used != style)
        p = self.doc.add_paragraph()
        self._set_pstyle(p, used, "Normal")
        if align:
            p.alignment = _ALIGN[align]
        for i, line in enumerate(str(text).split("\n")):
            if i:
                p.add_run().add_break()
            r = p.add_run(line)
            r.bold = bold
            r.italic = italic
            r.underline = underline
            if highlight:
                r.font.highlight_color = 7  # vàng
        return p

    def rich_para(self, runs: Sequence, style: str = S_BODY):
        """
        Đoạn văn nhiều kiểu chữ.

        Args:
            runs: Danh sách [chữ, kiểu]; kiểu là tổ hợp 'b' (đậm), 'i' (nghiêng),
                'h' (tô vàng).
        """
        p = self.doc.add_paragraph()
        self._set_pstyle(p, style, "Normal")
        for text, kind in runs:
            r = p.add_run(str(text))
            r.bold = "b" in kind
            r.italic = "i" in kind
            if "h" in kind:
                r.font.highlight_color = 7  # vàng
        return p

    def remark(self, text: str):
        """Thêm một đoạn nhận xét."""
        return self.para(text, style=S_REMARK)

    def bullets(self, items: Iterable[str], *, highlight: bool = False):
        """Thêm danh sách gạch đầu dòng dưới dạng đoạn văn có dấu gạch."""
        for it in items:
            if norm_text(it):
                self.para("- " + norm_text(it), highlight=highlight)

    def heading(self, text: str, level: int = 2, numbered_text: str | None = None):
        """Thêm tiêu đề mục. numbered_text cho phép tự đánh số, ví dụ '5.4.1.'."""
        self._after_table = False
        p = self.doc.add_paragraph()
        self._set_pstyle(p, f"heading {level}", "Normal")
        p.add_run((numbered_text + " " if numbered_text else "") + norm_text(text))
        p.paragraph_format.keep_with_next = True
        return p

    def subhead(self, text: str):
        """Mục con a./b./c./d. trong một giải pháp: in đậm nghiêng như báo cáo mẫu."""
        p = self.para(text, style=S_SUBHEAD, bold=True, italic=True)
        p.paragraph_format.keep_with_next = True
        return p

    def note(self, text: str, *, label: str = "Nhận xét:"):
        """
        Đoạn nhận xét kiểu báo cáo mẫu: nhãn 'Nhận xét:' in đậm, nghiêng, gạch chân,
        rồi nội dung in nghiêng.

        Bỏ qua khi nội dung rỗng.
        """
        text = norm_text(text)
        if not text:
            return None
        p = self.doc.add_paragraph()
        self._set_pstyle(p, self._body_style(S_BODY, text), "Normal")
        r = p.add_run(label)
        r.bold = True
        r.italic = True
        r.underline = True
        r2 = p.add_run(" " + text)
        r2.italic = True
        return p

    def italic_paras(self, texts: Iterable[str]):
        """Các đoạn văn in nghiêng (phần diễn giải chuẩn)."""
        for t in texts:
            if norm_text(t):
                self.para(t, italic=True)

    def _seq_next(self, kind: str) -> str:
        key = (kind, self.chapter)
        self._seq[key] = self._seq.get(key, 0) + 1
        return str(self._seq[key])

    def page_break(self):
        """Ngắt trang."""
        self._after_table = False
        self.doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    def placeholder(self, text: str):
        """Khung nhắc người dùng bổ sung nội dung thủ công."""
        p = self.para(f"[{norm_text(text)}]", italic=True, align="center")
        for r in p.runs:
            r.font.highlight_color = 7  # vàng
        return p

    # ── caption ──
    def _next_bookmark(self) -> int:
        self._bookmark_id += 1
        return self._bookmark_id

    def table_caption(self, title: str, cached: str | None = None):
        """
        Caption bảng: 'Bảng <chương>.' + trường SEQ + '. <tiêu đề>'.

        Caption nằm phía trên bảng, đúng như báo cáo mẫu.
        """
        self.n_tables += 1
        self._after_table = False
        cached = cached or self._seq_next("Bảng")
        p = self.doc.add_paragraph()
        self._set_pstyle(p, S_TABLE_CAPTION, "Normal")
        bid = self._next_bookmark()
        p._p.append(_el("w:bookmarkStart", id=bid, name=f"_Toc90{bid}"))
        p.add_run(f"Bảng {self.chapter}.")
        _runs_field(p, f" SEQ Bảng_{self.chapter}. \\* ARABIC ", cached)
        p.add_run(". " + norm_text(title))
        p._p.append(_el("w:bookmarkEnd", id=bid))
        return p

    def figure_caption(self, title: str, cached: str | None = None):
        """Caption hình: 'Hình <chương>.' + trường SEQ + '. <tiêu đề>', nằm dưới ảnh."""
        self.n_figures += 1
        self._after_table = False
        cached = cached or self._seq_next("Hình")
        p = self.doc.add_paragraph()
        self._set_pstyle(p, S_FIGURE_CAPTION, "Normal")
        bid = self._next_bookmark()
        p._p.append(_el("w:bookmarkStart", id=bid, name=f"_Toc91{bid}"))
        p.add_run(f"Hình {self.chapter}.")
        _runs_field(p, f" SEQ Hình_{self.chapter}. \\* ARABIC ", cached)
        p.add_run(". " + norm_text(title))
        p._p.append(_el("w:bookmarkEnd", id=bid))
        return p

    # ── bảng ──
    def table(self, spec: TableSpec, *, caption: bool = True, header_shade: bool = True):
        """
        Dựng một bảng từ đặc tả, kèm caption phía trên.

        Hàng tiêu đề được tô nền xám và lặp lại ở mỗi trang như báo cáo mẫu.
        """
        ncols = spec.grid_cols()
        nrows = len(spec.header) + len(spec.rows)
        if ncols == 0 or nrows == 0:
            return None

        want_landscape = (ncols >= WIDE_TABLE_COLS) if spec.landscape is None \
            else bool(spec.landscape)
        opened = False
        if want_landscape and not self._landscape:
            self.begin_landscape()
            opened = True

        if caption and spec.caption:
            self.table_caption(spec.caption)

        if self._reopened:
            # hai bảng sát nhau sẽ bị Word nhập làm một: chêm một đoạn trống
            body = [el for el in self.doc.element.body.iterchildren()
                    if el.tag != qn("w:sectPr")]
            if body and body[-1].tag == qn("w:tbl"):
                self.doc.add_paragraph()
            self._reopened = False

        t = self.doc.add_table(rows=nrows, cols=ncols)
        try:
            t.style = S_TABLE
        except KeyError:
            pass
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        page_width = self.content_width_dxa
        _table_fixed_width(t, page_width)
        weights = list(spec.widths) if spec.widths else [1.0] * ncols
        weights = (weights + [1.0] * ncols)[:ncols]
        total_w = float(sum(weights)) or 1.0
        col_dxa = [max(560, int(page_width * w / total_w)) for w in weights]
        _set_grid(t, col_dxa)

        size_pt = CELL_FONT_PT
        cell_sid = self._pstyle_id(S_CELL)
        col_count = t._column_count
        grid = None                      # cache t._cells; None = phải dựng lại
        taken = [[False] * ncols for _ in range(nrows)]
        all_rows = [(r, True) for r in spec.header] + [(r, False) for r in spec.rows]

        for ri, (row_cells, is_head) in enumerate(all_rows):
            ci = 0
            for raw in row_cells:
                c = C.of(raw)
                while ci < ncols and taken[ri][ci]:
                    ci += 1
                if ci >= ncols:
                    break
                cs = max(1, min(c.cs, ncols - ci))
                rs = max(1, min(c.rs, nrows - ri))
                if grid is None:
                    grid = t._cells
                cell = grid[ri * col_count + ci]
                if cs > 1 or rs > 1:
                    cell = cell.merge(grid[(ri + rs - 1) * col_count + ci + cs - 1])
                    grid = None          # merge đổi cấu trúc → vô hiệu cache
                for rr in range(ri, ri + rs):
                    for cc in range(ci, ci + cs):
                        taken[rr][cc] = True
                _set_cell_text(
                    cell, c.t,
                    bold=c.bold or is_head,
                    italic=c.italic,
                    align=_ALIGN[c.align],
                    size_pt=size_pt,
                    style_id=cell_sid,
                )
                sh = c.shade or (HEADER_SHADE if is_head else None)
                if sh and (header_shade or not is_head):
                    _shade(cell, sh)
                ci += cs

        for ri in range(len(spec.header)):
            _repeat_header(t.rows[ri])
        for row in t.rows:
            _no_split(row)
        if self._landscape:
            for ri in range(len(spec.header), nrows):
                _min_height(t.rows[ri], LANDSCAPE_ROW_DXA)
        _cell_margins(t)

        cells = t._cells
        n_cells = len(cells)
        for ci, dxa in enumerate(col_dxa):
            width = Emu(int(dxa * 635))          # 1 dxa = 1/20 pt = 635 EMU
            for ri in range(nrows):
                idx = ri * col_count + ci
                if idx >= n_cells:
                    break
                cells[idx].width = width
        if opened:
            self.end_landscape()
        self._after_table = True
        return t

    # ── hình ──
    def _figure_box(self) -> _Cell:
        """Bảng 1 ô không viền, căn giữa, bề rộng bằng vùng nội dung; trả về ô duy nhất."""
        self._after_table = False
        t = self.doc.add_table(rows=1, cols=1)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        _table_fixed_width(t, self.content_width_dxa)
        _set_grid(t, [self.content_width_dxa])
        _borderless(t)
        cell = t.cell(0, 0)
        cell.text = ""
        p = cell.paragraphs[0]
        self._set_pstyle(p, S_CELL_IMG, None)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return cell

    def _placeholder_in(self, cell: _Cell, text: str):
        """Khung nhắc (chữ nghiêng tô vàng) đặt trong ô."""
        r = cell.paragraphs[0].add_run(f"[{norm_text(text)}]")
        r.italic = True
        r.font.highlight_color = 7  # vàng

    def figure(self, images: Sequence[str], caption: str, *, layout: str | None = None):
        """
        Chèn một khối hình: mọi ảnh nằm chung trong bảng 1 ô không viền, caption phía dưới.

        Args:
            images: Danh sách đường dẫn ảnh (1 ảnh = bố cục đơn, 2 ảnh = cạnh nhau).
            caption: Tiêu đề hình.
            layout: 'single' hoặc 'pair'; để None thì tự chọn theo số ảnh.
        """
        imgs = [p for p in images if p and os.path.exists(p)]
        cell = self._figure_box()
        if not imgs:
            self._placeholder_in(cell, f"Chèn ảnh: {norm_text(caption)}")
            self.figure_caption(caption)
            return cell._parent
        if layout is None:
            layout = "pair" if len(imgs) >= 2 else "single"
        n = 2 if layout == "pair" else 1
        full = CONTENT_WIDTH_CM_LANDSCAPE if self._landscape else CONTENT_WIDTH_CM
        width = Cm(min(FIG_WIDTH_PAIR_CM, full / 2 - 0.3) if n == 2
                   else min(FIG_WIDTH_SINGLE_CM, full - 0.5))
        p = cell.paragraphs[0]
        for i, path in enumerate(imgs[:n]):
            if i:
                p.add_run(" ")
            p.add_run().add_picture(path, width=width)
        self.figure_caption(caption)
        return cell._parent

    def figure_row(self, images: Sequence[str], caption: str):
        """Mọi ảnh nằm trên một hàng, chia đều bề rộng vùng nội dung; caption phía dưới."""
        cell = self._figure_box()
        full = CONTENT_WIDTH_CM_LANDSCAPE if self._landscape else CONTENT_WIDTH_CM
        width = Cm((full - 0.6) / len(images))
        p = cell.paragraphs[0]
        for i, path in enumerate(images):
            if i:
                p.add_run(" ")
            p.add_run().add_picture(path, width=width)
        self.figure_caption(caption)
        return cell._parent

    def photo_slots(self, captions: Sequence[str], *, layout: str = "pair"):
        """Sinh khung ảnh trống (bảng 1 ô không viền) để dán ảnh, caption vẫn tự đánh số."""
        for cap in captions:
            cell = self._figure_box()
            self._placeholder_in(cell, f"Chèn ảnh: {norm_text(cap)}")
            self.figure_caption(cap)

    # ── lưu ──
    def save(self, path: str) -> str:
        """Lưu tài liệu, tự đóng phần trang ngang nếu còn đang mở."""
        self.end_landscape()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.doc.save(path)
        return path


class NullBuilder:
    """Bộ dựng rỗng thay DocBuilder khi chỉ cần thu văn bản nháp: mọi lệnh ghi đều bỏ qua."""

    n_tables = 0
    n_figures = 0

    def __init__(self, chapter: int = 0):
        self.chapter = chapter

    def __getattr__(self, name: str):
        return lambda *args, **kwargs: None


# ══════════════════════ Helper dựng ô số ══════════════════════

def num_cell(value, decimals: int = 0, *, missing: str = MISSING, align: str = "center") -> C:
    """Tạo ô chứa một số đã định dạng kiểu Việt Nam."""
    return C(t=vn_num(value, decimals, missing), align=align)


def text_cell(value, *, align: str = "left", bold: bool = False) -> C:
    """Tạo ô chứa chữ."""
    return C(t=norm_text(value), align=align, bold=bold)


def group_row(label: str, ncols: int) -> list:
    """Hàng nhóm trong bảng kỹ thuật: ô TT trống, nhãn nhóm in đậm chiếm phần còn lại."""
    return [C(t=""), C(t=norm_text(label), cs=ncols - 1, bold=True, align="left", shade=GROUP_SHADE)]


def sum_or_none(values) -> float | None:
    """Cộng các giá trị là số; trả về None nếu không có giá trị nào."""
    nums = [v for v in values if is_num(v)]
    return float(sum(nums)) if nums else None
