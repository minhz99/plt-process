"""Kiểm dẫn chứng của giá trị trích: trích dẫn có thật, số có trong trích dẫn, đơn vị."""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

from modules.baocao_ktnl import ho_so
from modules.ktnl import review

MAX_TRICH_DAN = 500
_DOI = str.maketrans({"‹": "<", "›": ">", "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
                      "―": "-", "−": "-", "“": '"', "”": '"', "„": '"'})


def chuan(s) -> str:
    text = unicodedata.normalize("NFC", str("" if s is None else s)).translate(_DOI)
    return " ".join(text.split()).casefold()


def _vi_tri(q: str, d: str):
    """Các vị trí `q` nằm trong `d` mà không cắt giữa từ hay giữa số."""
    i = d.find(q)
    while i >= 0:
        j = i + len(q)
        truoc, sau = d[max(0, i - 2):i], d[j:j + 2]
        ok = True
        if q[0].isdigit():
            ok = not (truoc and (truoc[-1].isalnum() or truoc[-1] == "_")) \
                and not re.search(r"\d[.,]$", truoc)
        elif q[0].isalpha():
            ok = not (truoc and truoc[-1].isalpha())
        if ok and q[-1].isdigit():
            ok = not sau[:1].isdigit() and not re.match(r"[.,]\d", sau)
        elif ok and q[-1].isalpha():
            ok = not sau[:1].isalpha()
        if ok:
            yield i
        i = d.find(q, i + 1)


def co_trong(trich_dan, doan) -> bool:
    if not isinstance(trich_dan, str) or len(trich_dan) > MAX_TRICH_DAN:
        return False
    q = chuan(trich_dan)
    if not any(c.isalnum() for c in q):
        return False
    return next(_vi_tri(q, chuan(doan)), None) is not None


# ── số ──

_CUM = re.compile(r"\d+(?:[.,]\d+)*")
_CUM_CACH = re.compile(r"(?<![\d.,])\d{1,3}(?: \d{3})+(?:[.,]\d+)?(?![\d])")


_KIEU_VIET = re.compile(r"(?<![\d.,])(?:\d+,\d{1,2}(?![\d,]|\.\d)|\d{1,3}(?:\.\d{3}){2,}(?!\d))")
_KIEU_ANH = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+\.\d+")


def kieu_viet(dong) -> bool:
    """Tài liệu viết số kiểu Việt: có 12,5 hoặc 1.234.567 và không có 1,234.5."""
    text = "\n".join(str(d) for d in dong)
    return bool(_KIEU_VIET.search(text)) and not _KIEU_ANH.search(text)


def _doc_cum(t: str, viet: bool = False) -> list[tuple[float, bool]]:
    """Các cách đọc một cụm số: (giá trị, có mơ hồ)."""
    if t.isdigit():
        return [(float(t), False)]
    if "." in t and "," in t:
        if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d+", t):
            return [(float(t.replace(".", "").replace(",", ".")), False)]
        if re.fullmatch(r"\d{1,3}(,\d{3})*\.\d+", t):
            return [(float(t.replace(",", "")), False)]
        return []
    seps = t.count(".") + t.count(",")
    if seps > 1:
        if re.fullmatch(r"\d{1,3}(\.\d{3}){2,}|\d{1,3}(,\d{3}){2,}", t):
            return [(float(t.replace(".", "").replace(",", "")), False)]
        return []
    head, tail = re.split(r"[.,]", t)
    out = [(float(f"{head}.{tail}"), False)]
    if len(tail) == 3 and len(head) <= 3 and head != "0":
        if viet and "." in t:
            return [(float(head + tail), False)]
        out = [(out[0][0], True), (float(head + tail), True)]
    return out


def so_trong(s: str, viet: bool = False) -> list[tuple[float, bool, int]]:
    """(giá trị, mơ hồ, vị trí cuối) của mọi số đọc được trong `s`."""
    out = []
    for m in _CUM.finditer(s or ""):
        out += [(v, mo_ho, m.end()) for v, mo_ho in _doc_cum(m.group(0), viet)]
    for m in _CUM_CACH.finditer(s or ""):
        out += [(v, mo_ho, m.end()) for v, mo_ho in _doc_cum(m.group(0).replace(" ", ""), viet)]
    return out


# ── đơn vị ──

# Đơn vị nhận ra được. Gồm cả đơn vị không đổi được (kWh, A, BTU/h…) để không nhận nhầm
# con số của chúng vào trường kW, kVA.
_DON_VI_BIET = frozenset("""
kw w mw gw hp cv kva va mva kvar var mvar kwh wh mwh gwh kwp kwe kwr kwth btu btu/h rt tr
v kv a ka ma ah hz rpm kcal kj mj gj toe ktoe
m2 m3 nm3 m mm cm km ha lít l ml kg g tấn t h giờ phút giây s ngày tháng năm
lux lm % °c °f bar mbar pa kpa mpa psi đ đồng vnd vnđ usd
""".split()) | {"mã lực"}
_BI_DANH = {"mét vuông": "m2", "mét khối": "m3", "lit": "lít", "lx": "lux", "ltr": "lít"}
_TREN_MAY = ("máy", "cái", "bộ", "chiếc", "tổ")
_MOT_DV = (r"(?:mã lực|mét vuông|mét khối|° ?[cf](?![^\W\d_])|%|"
           r"[^\W\d_]+[23]?(?: ?/ ?[^\W\d_]+[23]?)?)")
_SAU_SO = re.compile(r"( ?[\(\[]? ?)(" + _MOT_DV + r")(?![^\W_])")
_TOKEN = re.compile(r"(?<![^\W\d_])(" + _MOT_DV + r")(?![^\W_])")
_NGOAC = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_COT_DON_VI = re.compile(r"(?:^|\| )(?:đơn vị tính|đơn vị|đvt) ?: ?([^|]+)")
_CHUAN_DV = {"p_dinh_muc_kw": "kw", "p_do_kw": "kw", "p0_kw": "kw", "pk_kw": "kw",
             "s_kva": "kva", "dien_tich_m2": "m2", "he_so_su_dung": "1", "lux_do": "lux",
             "lux_yeu_cau": "lux", "tai_pct": "%", "thdi_pct": "%", "thdu_pct": "%",
             "tdd_pct": "%"}
_DOI_DV = {("w", "kw"): 0.001, ("mw", "kw"): 1000, ("hp", "kw"): 0.7457,
           ("mã lực", "kw"): 0.7355, ("va", "kva"): 0.001, ("mva", "kva"): 1000,
           ("tấn", "kg"): 1000, ("kg", "tấn"): 0.001, ("ha", "m2"): 10000, ("%", "1"): 0.01}


def _phang(text: str) -> str:
    """Số mũ viết liền thành chữ số, độ dài không đổi."""
    return text.replace("²", "2").replace("³", "3")


def don_vi(s, nam: bool = False) -> str:
    """Tên chuẩn của một đơn vị; `nam` thì bỏ đuôi "/năm" (lượng cả năm)."""
    text = _phang(chuan(s)).replace(" / ", "/").replace("° ", "°")
    head, _, tail = text.partition("/")
    if tail and ((nam and tail == "năm") or (not nam and tail in _TREN_MAY)):
        text = head
    return _BI_DANH.get(text, text)


def _la_don_vi(token: str, them: str = "") -> bool:
    return token in _DON_VI_BIET or bool(them) and token == them \
        or "/" in token and token.partition("/")[0] in _DON_VI_BIET


def _sau_so(text: str, std: str, nam: bool) -> str | None:
    m = _SAU_SO.match(text)
    if not m:
        return None
    token = don_vi(m.group(2), nam)
    # chữ dính liền con số mà không biết (15kwx) cũng là đơn vị lạ, không bỏ qua
    return token if _la_don_vi(token, std) or not m.group(1) else None


def _tieu_de(text: str, std: str, nam: bool) -> str | None:
    """Đơn vị trong phần đứng trước số: trong ngoặc trước, rồi tới chữ của tiêu đề cột."""
    co_nhan = ":" in text
    if co_nhan:
        text = text.rsplit(":", 1)[0]
    found = [t for part in _NGOAC.findall(text) for x in _TOKEN.findall(part)
             if _la_don_vi(t := don_vi(x, nam), std)]
    if not found and co_nhan:
        # một chữ cái ("bơm A") chỉ là đơn vị khi đứng riêng sau dấu phẩy cuối tiêu đề
        rieng = re.search(r", ?([^\W\d_]) ?$", text)
        found = [t for x in _TOKEN.findall(text)
                 if _la_don_vi(t := don_vi(x, nam), std) and len(t) > 1]
        if rieng and _la_don_vi(don_vi(rieng.group(1))):
            found.append(don_vi(rieng.group(1)))
    return found[-1] if found else None


def co_don_vi_ngoac(text: str) -> bool:
    """Chữ có đơn vị ghi trong ngoặc, như "Công suất (kW)"."""
    return any(_la_don_vi(don_vi(x)) for part in _NGOAC.findall(_phang(chuan(text)))
               for x in _TOKEN.findall(part))


def _o_chua(trich_dan: str, doan: str) -> tuple[str, int, int]:
    """(các ô bảng chứa trích dẫn, vị trí đầu, vị trí cuối của trích dẫn trong đó)."""
    d, q = chuan(doan), chuan(trich_dan)
    i = next(_vi_tri(q, d), 0)
    j = i + len(q)
    dau = d.rfind(" | ", 0, i)
    dau = 0 if dau < 0 else dau + 3
    cuoi = d.find(" | ", j)
    return d[dau:len(d) if cuoi < 0 else cuoi], max(0, i - dau), j - dau


_CAN_TREN = re.compile(r" ?(?:-|÷|~|đến) ?\d+(?:[.,]\d+)?")


def _don_vi_thay(gia_tri: float, trich_dan: str, doan: str, std: str, nam: bool,
                 viet: bool = False, khoang: bool = False) -> set[str]:
    """Các đơn vị nhìn thấy đi với con số: ngay sau số, tiêu đề cột, hoặc cột đơn vị."""
    o, dau, cuoi = _o_chua(trich_dan, doan)
    o = _phang(o)
    cot = _COT_DON_VI.search(chuan(doan)) if " | " in doan else None
    seen = set()
    for v, _mo_ho, end in so_trong(o[dau:cuoi], viet):
        if not math.isclose(v, gia_tri, rel_tol=1e-6):
            continue
        pos = dau + end
        a = o.rfind(" | ", 0, pos)
        b = o.find(" | ", pos)
        a = 0 if a < 0 else a + 3
        b = len(o) if b < 0 else b
        truoc = re.sub(r"[\d., ]+$", " ", o[a:pos])
        # khoảng "200 - 300 lux": đơn vị đứng sau cận trên áp cho cả cận dưới
        tren = _CAN_TREN.match(o[pos:b]) if khoang else None
        if tren:
            pos += tren.end()
        found = _sau_so(o[pos:b], std, nam) or _tieu_de(truoc, std, nam)
        if not found and cot:
            found = don_vi(cot.group(1), nam)
        if found:
            seen.add(found)
    return seen


def _doi_don_vi(truong: str, gia_tri: float, khai, trich_dan: str, doan: str, chuan_dv,
                viet: bool = False):
    """(giá trị đã đổi, lỗi). Trường có đơn vị chỉ nhận khi thấy đơn vị khớp hoặc đổi được."""
    nam = truong == "luong_nam"
    khai = don_vi(khai, nam) if khai else ""
    std = chuan_dv or ""
    seen = _don_vi_thay(gia_tri, trich_dan, doan, std, nam, viet, truong == "lux_yeu_cau")
    thay = ", ".join(sorted(seen))
    if khai and khai != std:
        if khai not in seen:
            them = f" (thấy '{thay}')" if seen else ""
            return None, f"đơn vị '{khai}' không đi với con số trong đoạn trích{them}"
        factor = _DOI_DV.get((khai, std))
        if factor is None:
            return None, f"không đổi được đơn vị '{khai}' sang '{std or '?'}'"
        return round(gia_tri * factor, 4), None
    if std in seen or (std == "1" and not seen):
        return gia_tri, None
    if seen:
        return None, (f"đoạn trích ghi đơn vị '{thay}', khác đơn vị '{std}' của trường; "
                      "giữ số gốc và khai don_vi_goc")
    return None, f"không thấy đơn vị '{std}' đi với con số trong đoạn trích"


# ── tên riêng, mã ──

_TU = re.compile(r"[^\W_]+(?:[-./][^\W_]+)*")
# viết tắt nghề và từ chung được viết hoa mà không cần có trong dữ liệu
_CHO_PHEP = frozenset(w.casefold() for w in """
TOE KTNL TKNL QLNL MBA LED VSD THD THDu THDi TDD COP EER PID ISO DO FO LPG CNG IGBT HVAC VRV VRF
AHU FCU BMS SCADA PLC UPS MCC MSB ACB MCCB CB RMS PF AC DC PCCC KCN CCN TNHH MTV CP TP UBND KTV
QĐ NĐ TT TCVN QCVN IEC IEEE EVN NPV IRR IE IE2 IE3 IE4 CO CO2 SO2 NOx O2 NH3 tCO2 kgCO2 m2 m3
VNĐ VND USD
Unload Load Chiller Boiler Motor Inverter Solar Freon Gas Online Offline Email Internet Website
Camera
Công Nhà Bệnh Tòa Toà Cơ Doanh Bộ Chính Việt Nam
Ban Phòng Tổ Khu Xưởng Kho Trạm Tủ Máy
PV VFD HP LNG KPI PDCA EnPI ESCO
""".split()) | {"việt nam"}
_LA_MA = re.compile(r"[IVX]+")
# âm tiết tiếng Việt viết không dấu: "Theo", "Trong" đứng đầu câu không phải tên riêng
_AM_TIET = re.compile(
    r"(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnprstvx])?"
    r"(?:uoi|uou|ieu|yeu|oai|oay|uay|uye|uya|ai|ao|au|ay|eo|eu|ia|ie|iu|oa|oe|oi|oo|ua|ue|ui|uo|"
    r"uu|uy|ye|a|e|i|o|u|y)(?:ch|ng|nh|c|m|n|p|t)?")


def ten_la(chu: str, nguon_chu: str) -> list[str]:
    """Tên riêng, viết tắt, mã chữ-số không có trong dữ liệu."""
    # "m²" như "m2"; số viết liền hay cách đơn vị là một
    sources = _phang(unicodedata.normalize("NFC", nguon_chu)).casefold()
    sources += "\n" + re.sub(r"(?<=\d) ([^\W\d_]+[23]?)(?![^\W_])",
                             lambda m: m.group(1) if m.group(1) in _DON_VI_BIET else m.group(0),
                             sources)

    def chung(w: str) -> bool:
        return w.casefold() in _CHO_PHEP or _LA_MA.fullmatch(w) is not None

    def co(text: str) -> bool:
        low = text.casefold()
        return chung(text) or re.search(
            r"(?<![^\W_])" + re.escape(low) + r"(?![^\W_])", sources) is not None

    out: list = []
    for line in _phang(unicodedata.normalize("NFC", chu)).split("\n"):
        line = re.sub(r"^\s*(?:-|##|\d+[.)])\s+", "", line)
        run: list = []
        end = 0
        dau_cau = True

        def dong_chuoi():
            ten = " ".join(run)
            if len(ten) > 1 and not co(ten) and not all(chung(w) for w in run):
                out.append(ten)
            run.clear()

        for m in _TU.finditer(line):
            gap = line[end:m.start()]
            end = m.end()
            if re.search(r"[.!?:]", gap):
                dau_cau = True
            if gap != " ":
                dong_chuoi()
            w = m.group(0)
            la_viet_tat = len(w) >= 2 and w.isalpha() and w.isupper()
            la_ma = any(c.isdigit() for c in w) and any(c.isalpha() for c in w)
            if (la_viet_tat or la_ma) and not co(w):
                out.append(w)
            if w[0].isupper() and not dau_cau:
                run.append(w)
            else:
                dong_chuoi()
                # đầu câu: chỉ xét từ không dấu mà không thể là âm tiết tiếng Việt
                if (w[0].isupper() and len(w) > 1 and w.isascii() and w.isalpha()
                        and not _AM_TIET.fullmatch(w.lower()) and not co(w)):
                    out.append(w)
            dau_cau = False
        dong_chuoi()
    return list(dict.fromkeys(out))


# ── kiểm một trường ──

_NGUYEN_VAN = {"ten", "ten_ngan", "dia_chi", "nguoi_dai_dien", "chuc_vu", "email", "vai_tro",
               "ma_hieu", "nuoc_sx", "khu_vuc", "loai", "don_vi"}
_SO = ("n", "h24", "d366", "r01", "m4")


@dataclass
class KetQuaTruong:
    gia_tri: object = None
    loi: str | None = None
    mo_ho: bool = False
    nguon: str = ""
    trich_dan: str = ""
    can_xem: str = ""       # chữ tự do đạt nhưng người cần xem lại


def _co_nguyen(gia_tri: str, chu: str, truong: str = "") -> bool:
    """`gia_tri` nằm trong `chu` trọn từ, trọn số; khoảng trắng bên trong không tính."""
    ky_tu = chuan(gia_tri).replace(" ", "")
    if not ky_tu:
        return False
    q = chuan(chu)
    noi = r"[.,/\-]" if truong == "so_chung_chi" else r"[.,]"
    for m in re.finditer("(?=(" + " ?".join(map(re.escape, ky_tu)) + "))", q):
        i, j = m.start(1), m.end(1)
        truoc, sau = q[:i], q[j:]
        if ky_tu[0].isalnum() and truoc[-1:].isalnum() \
                and not (truong == "don_vi" and truoc[-1].isdigit()):
            continue
        if ky_tu[-1].isalnum() and sau[:1].isalnum():
            continue
        if ky_tu[0].isdigit() and re.search(r"\d" + noi + "$", truoc):
            continue
        if ky_tu[-1].isdigit() and re.match(noi + r"\d", sau):
            continue
        return True
    return False


# một số điện thoại, mã số thuế: các nhóm chữ số nối bằng một dấu chấm, gạch, cách hoặc ngoặc
_CUM_SDT = re.compile(r"\d+(?:(?:[.\-]| |\) ?| ?\()\d+)*")


def _cum_so_khop(gia_tri: str, trich: str, doan: str) -> bool:
    """Mỗi cụm số của giá trị là trọn một cụm số của đoạn gốc, nằm trong trích dẫn."""
    q, d = chuan(trich), chuan(doan)
    khoang = [(i, i + len(q)) for i in _vi_tri(q, d)]

    def trong(a: int, b: int) -> bool:
        return any(i <= a and b <= j for i, j in khoang)

    co = set()
    for m in _CUM_SDT.finditer(d):
        if trong(*m.span()):
            co.add(re.sub(r"\D", "", m.group(0)))
        # hai số viết cách nhau một dấu cách: mỗi phần đủ dài cũng là một số
        for x in re.finditer(r"[^ ]+", m.group(0)):
            p = re.sub(r"\D", "", x.group(0))
            if len(p) >= 8 and trong(m.start() + x.start(), m.start() + x.end()):
                co.add(p)
    can = [re.sub(r"\D", "", c) for c in _CUM_SDT.findall(chuan(gia_tri))]
    return bool(can) and all(c in co for c in can)


_NGAY_THU_TU = (
    (re.compile(r"(?<!\d)(\d{1,2}) ?([./\-]) ?(\d{1,2}) ?\2 ?(\d{4})(?!\d)"), (4, 3, 1)),
    (re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)"), (1, 2, 3)),
    (re.compile(r"(?<!\d)(\d{1,2}) tháng (\d{1,2}) năm (\d{4})(?!\d)"), (3, 2, 1)),
)


def _cac_ngay(trich: str) -> set[tuple[int, int, int]]:
    """(năm, tháng, ngày) của các cụm ngày đủ ba phần trong trích dẫn."""
    q = chuan(trich)
    return {tuple(int(m.group(i)) for i in thu_tu)
            for mau, thu_tu in _NGAY_THU_TU for m in mau.finditer(q)}


def _ghep_dung(value: str, doan: str) -> bool:
    """Tên ghép: từ hai mảnh trở lên, mảnh nào cũng có nguyên văn trong đoạn được dẫn."""
    parts = [p.strip() for p in re.split(r" - |[,;()]", chuan(value)) if p.strip()]
    d = chuan(doan)
    return len(parts) > 1 and all(next(_vi_tri(p, d), None) is not None for p in parts)


# "22/0,4 kV", "22kV/0,4kV", "22±2x2,5%/0,4 kV"
_CAP_AP = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?) ?(kv|v)?"
                     r"(?: ?± ?\d+ ?[x×*] ?\d+(?:[.,]\d+)? ?%)?"
                     r" ?/ ?(\d+(?:[.,]\d+)?) ?(kv|v)(?![^\W\d_])")
_TRUONG_AP = ("dien_ap_vao", "dien_ap_ra")


def _cap_dien_ap(truong: str, value, trich: str) -> bool:
    """Vào là số đầu của cặp, ra là số sau; số nằm ngoài mọi cặp thì trường nào cũng nhận."""
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)(kv|v)?", chuan(value).replace(" ", ""))
    if not m:
        return False
    so, dv = m.group(1).replace(",", "."), m.group(2)
    q = chuan(trich)
    for c in _CAP_AP.finditer(q):
        member = (c.group(1), c.group(2) or c.group(4)) if truong == "dien_ap_vao" \
            else (c.group(3), c.group(4))
        if member[0].replace(",", ".") == so and dv in (None, member[1]):
            return True
    # đơn vị sau số cuối áp cho cả cặp nên phải bỏ cả cặp trước khi tìm số đứng riêng
    mau = r"(?<![\d.,])" + so.replace(".", "[.,]") + (r" ?" + dv if dv else "") \
        + r"(?![^\W\d_]|[.,]?\d)"
    return re.search(mau, _CAP_AP.sub(" | ", q)) is not None


_KHOANG = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?)( ?(?:lux|lx)?) ?(?:-|÷|~|đến) ?"
                     r"(\d+(?:[.,]\d+)?)(?![\d])")


def _bo_can_tren(trich: str) -> str:
    """Bỏ cận trên của khoảng "200 - 300"; "khu 2 - 500 lux" không phải khoảng."""
    def thay(m):
        duoi, tren = (float(m.group(i).replace(",", ".")) for i in (1, 3))
        return m.group(1) + m.group(2) if duoi < tren <= 5 * duoi else m.group(0)

    return _KHOANG.sub(thay, chuan(trich))


def _co_so(value, trich_dan: str, viet: bool = False) -> tuple[bool, bool]:
    for v, mo_ho, _end in so_trong(trich_dan, viet):
        if math.isclose(v, value, rel_tol=1e-6):
            return True, mo_ho
    return False, False


def _kiem_theo_kieu(truong, kieu, gia_tri, dc, doan_chu, don_vi_hang, viet,
                    doan_dan="", doan_tep="") -> KetQuaTruong:
    trich = dc["trich_dan"]
    out = KetQuaTruong(gia_tri, nguon=dc["nguon"], trich_dan=trich)
    q = chuan(trich)
    la_so = isinstance(gia_tri, (int, float)) and not isinstance(gia_tri, bool)
    if kieu == "m4" or truong == "nganh":
        return out                      # phân loại: chỉ cần trích dẫn thật
    if truong in _TRUONG_AP and _CAP_AP.search(q):
        # trích dẫn có cặp điện áp: chỉ xét theo vị trí, không so chuỗi con
        if not _cap_dien_ap(truong, gia_tri, trich):
            out.loi = "điện áp không đúng vị trí trong cặp của trích dẫn"
        return out
    if kieu in _SO:
        if not la_so or not math.isfinite(gia_tri):
            out.loi = "phải là số JSON"
            return out
        ok, out.mo_ho = _co_so(gia_tri, trich, viet)
        if not ok:
            out.loi = "con số không có trong trích dẫn"
            return out
        if truong == "lux_yeu_cau" and not _co_so(gia_tri, _bo_can_tren(trich), viet)[0]:
            out.loi = "trích dẫn ghi một khoảng, chỉ nhận cận dưới"
            return out
        khai = dc.get("don_vi_goc")
        chuan_dv = _CHUAN_DV.get(truong)
        if truong == "luong_nam":
            if not don_vi_hang:
                out.loi = "không rõ đơn vị của lượng nhiên liệu (thiếu don_vi)"
                return out
            chuan_dv = don_vi(don_vi_hang, True)
        if chuan_dv is None and not khai:
            return out
        out.gia_tri, out.loi = _doi_don_vi(truong, gia_tri, khai, trich, doan_chu, chuan_dv,
                                             viet)
        return out
    if kieu == "date":
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(gia_tri))
        if not m or tuple(int(x) for x in m.groups()) not in _cac_ngay(q):
            out.loi = "ngày không có đủ ngày, tháng, năm trong trích dẫn"
        return out
    if kieu == "x" and la_so:
        ok, out.mo_ho = _co_so(gia_tri, trich, viet)
        if not ok:
            out.loi = "con số không có trong trích dẫn"
        return out
    if kieu == "x" or truong in _NGUYEN_VAN:
        if not isinstance(gia_tri, str):
            out.loi = "phải là chữ"
            return out
        if truong in ("dien_thoai", "ma_so_thue"):
            dat = _cum_so_khop(gia_tri, trich, doan_chu)
        else:
            dat = _co_nguyen(gia_tri, trich, truong) \
                or (truong == "khu_vuc" and _ghep_dung(gia_tri, doan_chu))
        if not dat:
            out.loi = "giá trị không chép nguyên văn từ trích dẫn"
        return out
    texts = gia_tri if isinstance(gia_tri, list) else [gia_tri]
    if not all(isinstance(t, str) for t in texts):
        out.loi = "phải là chữ"
        return out
    la = review.new_numbers("\n".join(texts), [trich])
    if la:
        out.loi = f"có số không nằm trong trích dẫn: {', '.join(la)}"
        return out
    nguon_chu = doan_dan or doan_chu
    la = ten_la("\n".join(texts), nguon_chu)
    bia = ten_la("\n".join(texts), doan_tep or nguon_chu) if la else []
    if bia:
        out.loi = f"có tên riêng hoặc mã không nằm trong tài liệu được dẫn: {', '.join(bia)}"
    elif la:
        out.can_xem = f"diễn đạt lại, có tên lấy ngoài đoạn được dẫn: {', '.join(la)}"
    elif not all(_co_nguyen(t.strip(" .;"), nguon_chu) for t in texts):
        out.can_xem = "diễn đạt lại, không chép nguyên văn"
    return out


def kiem_truong(ds: str, truong: str, kieu: str, gia_tri, dan_chung, doan: dict,
                don_vi_hang=None, viet=frozenset()) -> KetQuaTruong:
    """Kiểm một trường; `doan` là các đoạn CỦA GÓI, nhiều dẫn chứng thì một cái đạt là đủ."""
    loi = "không có dẫn chứng"
    ung_vien = [d for d in dan_chung or [] if isinstance(d, dict) and d.get("truong") == truong]
    nguon = trich = ""
    doan_dan = "\n".join(dict.fromkeys(
        doan[str(d.get("nguon"))] for d in ung_vien
        if str(d.get("nguon")) in doan
        and co_trong(d.get("trich_dan"), doan[str(d.get("nguon"))])))
    tep_dan = {str(d.get("nguon")).split("#")[0] for d in ung_vien if str(d.get("nguon")) in doan}
    doan_tep = "\n".join(str(t) for c, t in doan.items() if c.split("#")[0] in tep_dan)
    for dc in ung_vien:
        nguon, trich = str(dc.get("nguon") or ""), str(dc.get("trich_dan") or "")
        if nguon not in doan:
            loi = f"mã đoạn '{nguon}' không có trong gói"
            continue
        if not co_trong(trich, doan[nguon]):
            loi = "trích dẫn không có trong đoạn đã nêu"
            continue
        out = _kiem_theo_kieu(truong, kieu, gia_tri, {**dc, "nguon": nguon, "trich_dan": trich},
                              doan[nguon], don_vi_hang, nguon.split("#")[0] in viet, doan_dan, doan_tep)
        if out.loi is None:
            out.loi = ho_so._loi_gia_tri(out.gia_tri, kieu)
        if out.loi is None:
            return out
        loi = out.loi
    return KetQuaTruong(gia_tri, loi, False, nguon, trich[:MAX_TRICH_DAN])
