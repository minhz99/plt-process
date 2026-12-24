"""Đánh lại số SEQ, điền sẵn mục lục/danh mục, làm sạch id và đặt số trang."""
from __future__ import annotations

import copy
import re

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn

from modules.ktnl.docx_kit import _el

_SEQ = re.compile(r"^\s*SEQ\s+(\S+)(.*)$", re.S)
_WP_DOCPR = qn("wp:docPr")


def _fields(p):
    """Các trường của một đoạn: (lệnh, run kết thúc hoặc None, các w:t kết quả, run separate)."""
    for simple in p.iter(qn("w:fldSimple")):
        yield simple.get(qn("w:instr")) or "", simple, list(simple.iter(qn("w:t"))), None
    stack = []
    for run in p.iter(qn("w:r")):
        for child in list(run):
            if child.tag == qn("w:fldChar"):
                kind = child.get(qn("w:fldCharType"))
                if kind == "begin":
                    stack.append({"instr": "", "results": [], "sep": None, "in_result": False})
                elif kind == "separate" and stack:
                    stack[-1]["sep"] = run
                    stack[-1]["in_result"] = True
                elif kind == "end" and stack:
                    f = stack.pop()
                    yield f["instr"], run, f["results"], f["sep"]
            elif child.tag == qn("w:instrText") and stack and not stack[-1]["in_result"]:
                stack[-1]["instr"] += child.text or ""
            elif child.tag == qn("w:t") and stack and stack[-1]["in_result"]:
                stack[-1]["results"].append(child)


def _text_el(value: str):
    t = _el("w:t")
    t.text = value
    return t


def danh_so(doc) -> dict[str, int]:
    """Viết lại số lưu sẵn của mọi trường SEQ theo thứ tự tài liệu."""
    counters: dict[str, int] = {}
    for p in list(doc.element.body.iter(qn("w:p"))):
        for instr, end, results, sep in list(_fields(p)):
            m = _SEQ.match(instr)
            if not m:
                continue
            name, rest = m.group(1), m.group(2)
            restart = re.search(r"\\r\s*(\d+)", rest)
            if restart:
                counters[name] = int(restart.group(1))
            elif r"\c" not in rest:
                counters[name] = counters.get(name, 0) + 1
            value = str(counters.get(name, 0))
            if results:
                results[0].text = value
                for other in results[1:]:
                    other.text = ""
            elif end.tag == qn("w:fldSimple"):
                run = _el("w:r")
                run.append(_text_el(value))
                end.append(run)
            else:
                run = _el("w:r")
                if sep is None:
                    run.append(_el("w:fldChar", fldCharType="separate"))
                run.append(_text_el(value))
                end.addprevious(run)
    return counters


def sua_id(doc) -> None:
    """docPr, bookmark không trùng; bỏ bookmark thiếu một đầu."""
    roots = [doc.element]
    for rel in doc.part.rels.values():
        if not rel.is_external and rel.reltype.endswith(("/header", "/footer")):
            roots.append(rel.target_part.element)
    n = 0
    for root in roots:
        for el in root.iter(_WP_DOCPR):
            n += 1
            el.set("id", str(n))

    open_marks: dict[str, list] = {}
    pairs = []
    orphans = []
    for el in doc.element.body.iter(qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
        bid = el.get(qn("w:id"))
        if el.tag == qn("w:bookmarkStart"):
            open_marks.setdefault(bid, []).append(el)
        elif open_marks.get(bid):
            pairs.append((open_marks[bid].pop(0), el))
        else:
            orphans.append(el)
    orphans += [el for items in open_marks.values() for el in items]
    for el in orphans:
        el.getparent().remove(el)
    names: set[str] = set()
    for i, (start, end) in enumerate(pairs, 1):
        start.set(qn("w:id"), str(i))
        end.set(qn("w:id"), str(i))
        name = base = start.get(qn("w:name")) or f"_bm{i}"
        k = 1
        while name in names:
            k += 1
            name = f"{base[:36]}_{k}"
        names.add(name)
        start.set(qn("w:name"), name)


# ── mục lục và danh mục ──

def _visible(p) -> str:
    out = []
    for el in p.iter(qn("w:t"), qn("w:br"), qn("w:tab")):
        out.append((el.text or "") if el.tag == qn("w:t") else " ")
    return " ".join("".join(out).split())


def _style_id(doc, name: str) -> str:
    try:
        return doc.styles[name].style_id
    except KeyError:
        style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = doc.styles["Normal"]
        return style.style_id


def _bookmark(p, k: int) -> str:
    name = f"_Toc92{k:06d}"
    start = _el("w:bookmarkStart", id=str(800000 + k), name=name)
    ppr = p.find(qn("w:pPr"))
    if ppr is not None:
        ppr.addnext(start)
    else:
        p.insert(0, start)
    p.append(_el("w:bookmarkEnd", id=str(800000 + k)))
    return name


def _run(child):
    r = _el("w:r")
    r.append(child)
    return r


def _entry(style_id: str, anchor: str, text: str):
    p = _el("w:p")
    ppr = _el("w:pPr")
    ppr.append(_el("w:pStyle", val=style_id))
    p.append(ppr)
    link = _el("w:hyperlink", anchor=anchor, history="1")
    t = _text_el(text)
    t.set(qn("xml:space"), "preserve")
    link.append(_run(t))
    p.append(link)
    return p


def _field_block(instr: str, entries: list) -> None:
    """Bọc các dòng trong một trường phức trải nhiều đoạn."""
    first, last = entries[0], entries[-1]
    it = _el("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = f" {instr} "
    head = [_run(_el("w:fldChar", fldCharType="begin")), _run(it),
            _run(_el("w:fldChar", fldCharType="separate"))]
    for i, r in enumerate(head):
        first.insert(1 + i, r)
    last.append(_run(_el("w:fldChar", fldCharType="end")))


def _empty() -> list:
    p = _el("w:p")
    t = _text_el("(Không có)")
    p.append(_run(t))
    return [p]


def dien_muc_luc(doc) -> None:
    """Thay các dấu [[MUC_LUC]], [[DM_BANG]], [[DM_HINH]] bằng danh mục đã điền sẵn."""
    body = doc.element.body
    levels = {}
    for level in (1, 2, 3):
        levels[doc.styles[f"heading {level}"].style_id] = level
    headings: list[tuple[int, str, str]] = []
    captions: dict[str, list[tuple[str, str, str]]] = {"Bảng": [], "Hình": []}
    markers = {}
    k = 0
    for p in list(body.iter(qn("w:p"))):
        text = _visible(p)
        if text in ("[[MUC_LUC]]", "[[DM_BANG]]", "[[DM_HINH]]"):
            markers[text] = p
            continue
        st = p.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
        level = levels.get(st.get(qn("w:val"))) if st is not None else None
        if level and text:
            k += 1
            headings.append((level, _bookmark(p, k), text))
            continue
        for instr, _end, _results, _sep in _fields(p):
            m = _SEQ.match(instr)
            if m and m.group(1).startswith(("Bảng_", "Hình_")):
                k += 1
                captions[m.group(1)[:4]].append((m.group(1), _bookmark(p, k), text))
                break

    def place(marker: str, elements: list):
        p = markers.get(marker)
        if p is None:
            return
        for el in elements:
            p.addprevious(el)
        p.getparent().remove(p)

    toc = [_entry(_style_id(doc, f"toc {level}"), name, text) for level, name, text in headings]
    if toc:
        _field_block(r'TOC \o "1-3" \h \z \u', toc)
    place("[[MUC_LUC]]", toc or _empty())
    tof = _style_id(doc, "table of figures")
    for marker, kind in (("[[DM_BANG]]", "Bảng"), ("[[DM_HINH]]", "Hình")):
        out: list = []
        groups: dict[str, list] = {}
        for seq, name, text in captions[kind]:
            groups.setdefault(seq, []).append(_entry(tof, name, text))
        for seq, entries in groups.items():
            _field_block(rf'TOC \h \z \c "{seq}"', entries)
            out.extend(entries)
        place(marker, out or _empty())


# ── số trang ──

def _page_field(paragraph):
    for child in (_el("w:fldChar", fldCharType="begin"), None,
                  _el("w:fldChar", fldCharType="separate"), _text_el("1"),
                  _el("w:fldChar", fldCharType="end")):
        if child is None:
            child = _el("w:instrText")
            child.set(qn("xml:space"), "preserve")
            child.text = " PAGE "
        paragraph._p.append(_run(child))


def dat_phan_trang(doc, chu_dau_trang: str) -> None:
    """Bìa không số trang; phần đầu số La Mã; thân bắt đầu từ 1."""
    sects = list(doc.element.body.iter(qn("w:sectPr")))
    for sect in sects:
        for tag in ("w:headerReference", "w:footerReference", "w:pgNumType", "w:titlePg"):
            for el in sect.findall(qn(tag)):
                sect.remove(el)
    settings = doc.settings.element
    for el in settings.findall(qn("w:evenAndOddHeaders")):
        settings.remove(el)
    if len(sects) < 3:
        return
    for sect, fmt in ((sects[1], "lowerRoman"), (sects[2], "decimal")):
        num = _el("w:pgNumType", fmt=fmt, start="1")
        cols = sect.find(qn("w:cols"))
        if cols is not None:
            cols.addprevious(num)
        else:
            sect.find(qn("w:pgMar")).addnext(num)
    section = doc.sections[1]
    header, footer = section.header, section.footer
    header.is_linked_to_previous = False
    footer.is_linked_to_previous = False
    hp = header.paragraphs[0]
    hp.alignment = 1
    run = hp.add_run(chu_dau_trang)
    run.italic = True
    fp = footer.paragraphs[0]
    fp.alignment = 1
    _page_field(fp)


_SAU_UPDATE_FIELDS = (
    "hdrShapeDefaults", "footnotePr", "endnotePr", "compat", "docVars", "rsids", "mathPr",
    "attachedSchema", "themeFontLang", "clrSchemeMapping", "doNotIncludeSubdocsInStats",
    "doNotAutoCompressPictures", "forceUpgrade", "captions", "readModeInkLockDown",
    "smartTagType", "schemaLibrary", "shapeDefaults", "doNotEmbedSmartTags", "decimalSymbol",
    "listSeparator")


def bat_cap_nhat_khi_mo(path: str) -> None:
    """Đặt w:updateFields để Word cập nhật trường khi mở file."""
    doc = Document(path)
    settings = doc.settings.element
    for el in settings.findall(qn("w:updateFields")):
        settings.remove(el)
    flag = _el("w:updateFields", val="true")
    for child in settings:
        if child.tag.split("}")[1] in _SAU_UPDATE_FIELDS:
            child.addprevious(flag)
            break
    else:
        settings.append(flag)
    doc.save(path)
