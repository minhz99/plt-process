# -*- coding: utf-8 -*-
"""
Vẽ biểu đồ Sankey (dòng năng lượng) bằng matplotlib, xuất ảnh PNG.

Đây là bản Python của macro Excel ``excel-macros/modSankey.bas``: cùng cách dàn
cột, cùng thuật toán chọn tỷ lệ, cùng bảng màu, cách đặt nhãn và định dạng số
kiểu Việt Nam. Toạ độ tính bằng point giống macro, hình xuất ra có kích thước
đúng bằng khung Sankey nên cỡ chữ khai báo bằng point là cỡ chữ thật.

Dữ liệu vào có hai dạng:
- ``draw_sankey(stages, matrices)``: danh sách nhãn từng cột và ma trận luồng
  giữa hai cột liền nhau (giống vùng chọn của macro).
- ``from_edges(edges)``: danh sách (nguồn, đích, giá trị); cột được tự xếp.
  ``read_sankey_excel`` đọc dạng này từ file Excel.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Polygon, Rectangle

from modules.ktnl.vnnum import is_num

DPI = 220

# Hằng số bố cục, giữ nguyên giá trị của macro (đơn vị: point)
CHART_H = 570.0
NODE_W = 68.0
NODE_W_MID = 94.0
LABEL_H = 20.0
NODE_TITLE_FONT = 12.0
NODE_TITLE_H = 26.0
LEGEND_FONT = 12.5
LEGEND_H = 26.0
NODE_VALUE_FONT = 12.0
FLOW_VALUE_FONT = 12.0
FLOW_LABEL_H = 20.0
FLOW_LABEL_GAP = 22.0
GAP_NODE = 30.0
MIN_NODE_H = 17.007874
MIN_FLOW_H = 3.0
LEGEND_OFFSET = 36.0
SPAN_COL = 400.0
CURVE_STEPS = 48
TOP_Y = 100.0     # khoảng trống phía trên cho tên nút và nhãn luồng
LEFT_X = 60.0

SOURCE_COLORS = [(47, 128, 237), (242, 99, 82), (242, 190, 45), (155, 89, 182),
                 (26, 188, 156), (230, 126, 34), (52, 152, 219), (233, 30, 99),
                 (0, 137, 123), (121, 85, 72), (92, 107, 192), (96, 125, 139)]
END_COLORS = [(76, 175, 110), (145, 153, 163), (239, 83, 80), (66, 165, 245),
              (171, 71, 188), (255, 167, 38), (0, 137, 123), (121, 85, 72),
              (92, 107, 192), (233, 30, 99), (47, 128, 237), (242, 190, 45)]
MID_COLORS = [(120, 144, 180), (84, 130, 53), (192, 80, 77), (79, 129, 189),
              (128, 100, 162), (75, 172, 198), (247, 150, 70), (155, 187, 89),
              (146, 208, 80), (54, 96, 146), (227, 108, 10), (49, 133, 156),
              (96, 73, 122), (118, 146, 60), (149, 55, 53), (31, 73, 125)]

TITLE_COLOR = (45, 52, 62)
LEGEND_TEXT_COLOR = (75, 82, 90)
MID_BORDER = (55, 63, 72)
BG_BORDER = (225, 230, 238)
RIBBON_ALPHA = 1 - 0.28


class SankeyError(ValueError):
    """Dữ liệu Sankey không hợp lệ."""


def _rgb(c) -> tuple[float, float, float]:
    return (c[0] / 255, c[1] / 255, c[2] / 255)


def _darken(c, factor: float):
    return tuple(round(v * factor) for v in c)


def fmt_number(value: float) -> str:
    """Định dạng số giống SK_FormatNumber: tối đa 2 chữ số lẻ, chấm nghìn, phẩy thập phân."""
    if value != 0 and abs(value) < 1e-8:
        return f"{value:.3E}".replace(".", ",")
    if value != 0 and abs(value) < 0.01:
        s = f"{value:.8f}".rstrip("0").rstrip(".")
    else:
        s = f"{value:.2f}".rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    whole, _, frac = s.partition(".")
    sign = "-" if whole.startswith("-") else ""
    whole = whole.lstrip("-")
    groups = []
    while len(whole) > 3:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    groups.insert(0, whole)
    out = sign + ".".join(groups)
    return out + ("," + frac if frac else "")


def _smooth(y0: float, y1: float, t: float) -> float:
    return y0 + (y1 - y0) * t * t * (3 - 2 * t)


def _label_width(txt: str) -> float:
    return max(28.0, len(txt) * (FLOW_VALUE_FONT * 0.7) + 8)


def _legend_width(caption: str) -> float:
    return max(78.0, len(caption) * LEGEND_FONT * 0.63 + 30)


@dataclass
class _Data:
    labels: list[list[str]]
    flows: list[list[list[float]]]          # flows[g][i][j], g = 0..S-2
    node_value: list[list[float]] = field(default_factory=list)
    active: list[list[bool]] = field(default_factory=list)
    color: list[list[tuple]] = field(default_factory=list)
    max_col_sum: float = 0.0

    @property
    def n(self) -> int:
        return len(self.labels)


def _load(stages, matrices) -> _Data:
    """Kiểm tra và chuẩn hoá dữ liệu (tương ứng SK_LoadData)."""
    if len(stages) < 2 or len(matrices) != len(stages) - 1:
        raise SankeyError("Cần ít nhất 2 cột nhãn; số ma trận = số cột - 1.")
    labels = []
    for st, col in enumerate(stages, 1):
        if not col:
            raise SankeyError(f"Cột nhãn {st} rỗng.")
        labels.append([str(x).strip() if x is not None and str(x).strip() else f"({st}.{i})"
                       for i, x in enumerate(col, 1)])
    flows = []
    total = 0.0
    for g, m in enumerate(matrices):
        n1, n2 = len(labels[g]), len(labels[g + 1])
        rows = [list(r) for r in m]
        if len(rows) == n2 and rows and len(rows[0]) == n1 and not (len(rows) == n1 and len(rows[0]) == n2):
            rows = [list(r) for r in zip(*rows)]       # cho phép ma trận chuyển vị
        if len(rows) != n1 or any(len(r) != n2 for r in rows):
            raise SankeyError(f"Sai kích thước ma trận {g + 1}: cần {n1}x{n2} (hoặc {n2}x{n1}).")
        fm = []
        for i, r in enumerate(rows):
            fr = []
            for j, v in enumerate(r):
                ctx = f"cặp {g + 1} ('{labels[g][i]}' -> '{labels[g + 1][j]}')"
                if v is None or (isinstance(v, str) and not v.strip()):
                    v = 0.0
                try:
                    v = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
                except (TypeError, ValueError):
                    raise SankeyError(f"Không phải giá trị số tại {ctx}: {v}") from None
                if not is_num(v):
                    raise SankeyError(f"Giá trị lỗi tại {ctx}.")
                if v < 0:
                    raise SankeyError(f"Không cho phép số âm tại {ctx}.")
                fr.append(v)
                total += v
            fm.append(fr)
        flows.append(fm)
    if total <= 0:
        raise SankeyError("Tổng lượng phải lớn hơn 0.")

    d = _Data(labels, flows)
    for st in range(d.n):
        vin = [0.0] * len(labels[st])
        vout = [0.0] * len(labels[st])
        if st > 0:
            for i, r in enumerate(flows[st - 1]):
                for j, v in enumerate(r):
                    vin[j] += v
        if st < d.n - 1:
            for i, r in enumerate(flows[st]):
                vout[i] += sum(r)
        vals = [max(a, b) for a, b in zip(vin, vout)]
        d.node_value.append(vals)
        d.active.append([v > 0 for v in vals])
        d.max_col_sum = max(d.max_col_sum, sum(vals))

    for st in range(d.n):
        cols, idx = [], 0
        for i in range(len(labels[st])):
            if d.active[st][i]:
                idx += 1
                if st == 0:
                    c = SOURCE_COLORS[(idx - 1) % len(SOURCE_COLORS)]
                elif st == d.n - 1:
                    c = END_COLORS[(idx - 1) % len(END_COLORS)]
                else:
                    c = MID_COLORS[((st - 1) * 4 + idx - 1) % 16]
            else:
                c = (200, 200, 200)
            cols.append(c)
        d.color.append(cols)
    return d


def _flow_color(d: _Data, g: int, i: int, j: int):
    if g == 0:
        return d.color[0][i]
    if g + 1 == d.n - 1:
        return d.color[d.n - 1][j]
    return d.color[g][i]


def _shown(v: float, scale: float) -> float:
    return 0.0 if v <= 0 else max(MIN_FLOW_H, v * scale)


def _shown_heights(d: _Data, scale: float):
    hin = [[0.0] * len(c) for c in d.labels]
    hout = [[0.0] * len(c) for c in d.labels]
    for g, m in enumerate(d.flows):
        for i, r in enumerate(m):
            for j, v in enumerate(r):
                if v > 0:
                    h = _shown(v, scale)
                    hout[g][i] += h
                    hin[g + 1][j] += h
    return hin, hout


def _stack_height(d: _Data, hin, hout) -> float:
    best = 0.0
    for st in range(d.n):
        cnt = sum(d.active[st])
        h = max(cnt - 1, 0) * GAP_NODE
        for i in range(len(d.labels[st])):
            if d.active[st][i]:
                h += max(hin[st][i], hout[st][i], MIN_NODE_H)
        best = max(best, h)
    return best


@dataclass
class _Layout:
    x: list[float]
    node_w: list[float]
    top: float
    scale: float
    stack: float
    node_h: list[list[float]]
    node_y: list[list[float]]
    in_y: list[list[float]]
    out_y: list[list[float]]


def _layout(d: _Data, chart_h: float, span: float) -> _Layout:
    """Tính vị trí nút (tương ứng SK_MakeLayout): tìm tỷ lệ lớn nhất vừa chiều cao khung."""
    node_w = [NODE_W if st in (0, d.n - 1) else NODE_W_MID for st in range(d.n)]
    x = [LEFT_X]
    for st in range(1, d.n):
        x.append(x[-1] + node_w[st - 1] + span)

    hin, hout = _shown_heights(d, 0.0)
    chart_h = max(chart_h, _stack_height(d, hin, hout) + 12)
    lo, hi = 0.0, chart_h / d.max_col_sum
    for _ in range(60):
        mid = (lo + hi) / 2
        hin, hout = _shown_heights(d, mid)
        if _stack_height(d, hin, hout) <= chart_h:
            lo = mid
        else:
            hi = mid
    if lo <= 0:
        raise SankeyError("Tỷ lệ Sankey không hợp lệ.")
    hin, hout = _shown_heights(d, lo)
    stack = _stack_height(d, hin, hout)

    node_h, node_y, in_y, out_y = [], [], [], []
    for st in range(d.n):
        k = len(d.labels[st])
        nh = [max(hin[st][i], hout[st][i], MIN_NODE_H) if d.active[st][i] else 0.0 for i in range(k)]
        cnt = sum(d.active[st])
        total = sum(nh)
        gap = (stack - total) / (cnt - 1) if cnt > 1 else 0.0
        y = TOP_Y if cnt > 1 else TOP_Y + (stack - total) / 2
        ny, iy, oy = [0.0] * k, [0.0] * k, [0.0] * k
        for i in range(k):
            if d.active[st][i]:
                ny[i] = y
                iy[i] = y + (nh[i] - hin[st][i]) / 2
                oy[i] = y + (nh[i] - hout[st][i]) / 2
                y += nh[i] + gap
        node_h.append(nh)
        node_y.append(ny)
        in_y.append(iy)
        out_y.append(oy)
    return _Layout(x, node_w, TOP_Y, lo, stack, node_h, node_y, in_y, out_y)


def _place_labels(items, top_limit: float, bottom_limit: float):
    """Dàn nhãn giá trị luồng để không chồng nhau (tương ứng SK_DrawPositionedLabels)."""
    order = sorted(range(len(items)), key=lambda k: items[k]["y"])
    placed = []
    for pos, k in enumerate(order):
        it = items[k]
        y = max(it["y"] - FLOW_LABEL_H / 2, top_limit)
        wa = _label_width(it["text"])
        for _ in range(len(items) + 2):
            clash = False
            for q in range(pos):
                other = items[order[q]]
                wb = _label_width(other["text"])
                if it["x"] < other["x"] + wb + 3 and other["x"] < it["x"] + wa + 3:
                    if y < placed[q] + FLOW_LABEL_GAP and y + FLOW_LABEL_H > placed[q]:
                        y = placed[q] + FLOW_LABEL_GAP
                        clash = True
            if not clash:
                break
        y = min(y, bottom_limit - FLOW_LABEL_H)
        placed.append(y)
        it["top"] = y


def _font_family() -> str:
    from matplotlib import font_manager
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("Arial", "Liberation Sans", "DejaVu Sans"):
        if name in have:
            return name
    return "sans-serif"


def draw_sankey(outdir: str, name: str, stages, matrices, *, title: str = "",
                chart_h: float = CHART_H, span: float = SPAN_COL, legend: bool = True) -> str:
    """
    Vẽ Sankey và lưu PNG.

    Args:
        outdir: Thư mục lưu ảnh.
        name: Tên file (không đuôi).
        stages: Danh sách cột, mỗi cột là danh sách nhãn nút.
        matrices: matrices[g][i][j] là luồng từ nút i của cột g sang nút j của cột g+1.
        title: Tiêu đề in phía trên (tuỳ chọn).
        chart_h: Chiều cao vùng nút (point).
        span: Khoảng cách giữa hai cột (point).
        legend: Có vẽ chú giải nút đầu/cuối hay không.

    Returns:
        str: Đường dẫn file PNG.
    """
    d = _load(stages, matrices)
    lay = _layout(d, chart_h, span)
    texts: list[tuple] = []      # (x, y, text, size, bold, color, ha, va)
    patches: list = []

    # Dải luồng
    in_ptr = [list(r) for r in lay.in_y]
    out_ptr = [list(r) for r in lay.out_y]
    f_top: dict = {}
    for g in range(d.n - 1):
        x1 = lay.x[g] + lay.node_w[g]
        x2 = lay.x[g + 1]
        for i, r in enumerate(d.flows[g]):
            for j, v in enumerate(r):
                if v <= 0:
                    continue
                h = _shown(v, lay.scale)
                y1, y2 = out_ptr[g][i], in_ptr[g + 1][j]
                f_top[(g, i, j)] = (y1, y2)
                ts = [k / CURVE_STEPS for k in range(CURVE_STEPS + 1)]
                top = [(x1 + (x2 - x1) * t, _smooth(y1, y2, t)) for t in ts]
                bot = [(x1 + (x2 - x1) * t, _smooth(y1 + h, y2 + h, t)) for t in reversed(ts)]
                patches.append(Polygon(top + bot, closed=True, facecolor=_rgb(_flow_color(d, g, i, j)),
                                       alpha=RIBBON_ALPHA, edgecolor="none", zorder=1))
                out_ptr[g][i] += h
                in_ptr[g + 1][j] += h

    # Nhãn giá trị luồng
    for g in range(d.n - 1):
        x1 = lay.x[g] + lay.node_w[g]
        x2 = lay.x[g + 1]
        items = []
        for j in range(len(d.labels[g + 1])):
            for i in range(len(d.labels[g])):
                v = d.flows[g][i][j]
                if v <= 0:
                    continue
                txt = fmt_number(v)
                w = _label_width(txt)
                if d.n == 2:
                    cx = (x1 + x2) / 2
                elif g + 1 < d.n - 1:
                    cx = x2 - 4 - w / 2
                else:
                    cx = x1 + 4 + w / 2
                t = min(max((cx - x1) / (x2 - x1), 0.0), 1.0)
                y1, y2 = f_top[(g, i, j)]
                cy = _smooth(y1, y2, t) + _shown(v, lay.scale) / 2
                items.append({"x": cx - w / 2, "y": cy, "text": txt, "w": w,
                              "color": _darken(_flow_color(d, g, i, j), 0.48)})
        _place_labels(items, lay.top - 52, lay.top + lay.stack + 18)
        for it in items:
            texts.append((it["x"] + it["w"] / 2, it["top"] + FLOW_LABEL_H / 2, it["text"],
                          FLOW_VALUE_FONT, True, it["color"], "center", "center"))

    # Nút
    for st in range(d.n):
        end = st in (0, d.n - 1)
        for i, lbl in enumerate(d.labels[st]):
            if not d.active[st][i]:
                continue
            x, y, w, h = lay.x[st], lay.node_y[st][i], lay.node_w[st], lay.node_h[st][i]
            if end:
                patches.append(Rectangle((x, y), w, h, facecolor=_rgb(d.color[st][i]),
                                         edgecolor="white", linewidth=0.75, zorder=2))
                val_color = (255, 255, 255)
            else:
                patches.append(Rectangle((x, y), w, h, facecolor="white",
                                         edgecolor=_rgb(MID_BORDER), linewidth=1.25, zorder=2))
                val_color = (35, 35, 35)
            texts.append((x + w / 2, y + h / 2, fmt_number(d.node_value[st][i]),
                          NODE_VALUE_FONT, True, val_color, "center", "center"))
            texts.append((x + w / 2, y - 2, lbl, NODE_TITLE_FONT, True, TITLE_COLOR,
                          "center", "bottom"))

    # Chú giải: nút cột đầu và cột cuối
    left = lay.x[0]
    right = lay.x[-1] + lay.node_w[-1]
    leg_y = lay.top + lay.stack + LEGEND_OFFSET
    bottom = lay.top + lay.stack + 18
    if legend:
        lx = left
        for st in (0, d.n - 1):
            for i, lbl in enumerate(d.labels[st]):
                if not d.active[st][i]:
                    continue
                w = _legend_width(lbl)
                if lx + w > right and lx > left:
                    lx = left
                    leg_y += LEGEND_H + 5
                patches.append(Rectangle((lx, leg_y + 5), 16, 16, facecolor=_rgb(d.color[st][i]),
                                         edgecolor="none", zorder=2))
                texts.append((lx + 24, leg_y + LEGEND_H / 2, lbl, LEGEND_FONT, False,
                              LEGEND_TEXT_COLOR, "left", "center"))
                lx += w + 12
        bottom = leg_y + LEGEND_H + 18

    min_x, max_x = left - 60, right + 60
    min_y = lay.top - 100 + (0 if title else 30)
    if title:
        texts.append(((min_x + max_x) / 2, min_y + 22, title, 15, True, TITLE_COLOR,
                      "center", "center"))
    width, height = max_x - min_x, bottom - min_y

    fig = plt.figure(figsize=(width / 72, height / 72))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(min_x, max_x)
    ax.set_ylim(bottom, min_y)
    ax.axis("off")
    ax.add_patch(FancyBboxPatch((min_x + 1, min_y + 1), width - 2, height - 2,
                                boxstyle="round,pad=0,rounding_size=6", facecolor="white",
                                edgecolor=_rgb(BG_BORDER), linewidth=1, zorder=0))
    for p in patches:
        ax.add_patch(p)
    family = _font_family()
    for x, y, txt, size, bold, color, ha, va in texts:
        ax.text(x, y, txt, fontsize=size, fontweight="bold" if bold else "normal",
                color=_rgb(color), ha=ha, va=va, family=family, zorder=3)

    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"{name}.png")
    fig.savefig(path, dpi=DPI, facecolor="white")
    plt.close(fig)
    return path


def from_edges(edges) -> tuple[list[list[str]], list[list[list[float]]]]:
    """
    Dựng cột và ma trận từ danh sách (nguồn, đích, giá trị).

    Cột của mỗi nút = đường dài nhất từ nút gốc; nút không có luồng ra được dồn về
    cột cuối. Luồng phải nối hai cột liền nhau, nếu nhảy cột cần thêm nút trung gian.
    """
    order: list[str] = []
    agg: dict[tuple[str, str], float] = {}
    for src, dst, val in edges:
        src, dst = str(src).strip(), str(dst).strip()
        if not src or not dst:
            continue
        if src == dst:
            raise SankeyError(f"Luồng '{src}' trỏ về chính nó.")
        for nm in (src, dst):
            if nm not in order:
                order.append(nm)
        agg[(src, dst)] = agg.get((src, dst), 0.0) + float(val)
    if not agg:
        raise SankeyError("Không có luồng nào.")

    succ: dict[str, list[str]] = {n: [] for n in order}
    for (s, t) in agg:
        succ[s].append(t)
    level: dict[str, int] = {}
    visiting: set[str] = set()

    def depth(n: str) -> int:          # số bước dài nhất từ n tới nút cuối
        if n in level:
            return level[n]
        if n in visiting:
            raise SankeyError(f"Luồng tạo vòng lặp tại '{n}'.")
        visiting.add(n)
        level[n] = 1 + max((depth(t) for t in succ[n]), default=-1)
        visiting.discard(n)
        return level[n]

    n_stage = 1 + max(depth(n) for n in order)
    if n_stage < 2:
        raise SankeyError("Cần ít nhất 2 cột.")
    # Cột = n_stage-1-depth: nút cuối nằm cột cuối, nguồn sớm nhất ở cột đầu
    col = {n: n_stage - 1 - level[n] for n in order}
    stages = [[n for n in order if col[n] == st] for st in range(n_stage)]
    for (s, t) in agg:
        if col[t] - col[s] != 1:
            raise SankeyError(f"Luồng '{s}' -> '{t}' nhảy qua nhiều cột; "
                              "hãy thêm nút trung gian để luồng nối hai cột liền nhau.")
    matrices = []
    for g in range(n_stage - 1):
        matrices.append([[agg.get((s, t), 0.0) for t in stages[g + 1]] for s in stages[g]])
    return stages, matrices


_HEAD_SRC = ("nguon", "tu", "source", "from")
_HEAD_DST = ("dich", "den", "target", "to")
_HEAD_VAL = ("gia tri", "luong", "value", "so lieu")


def read_sankey_excel(path: str) -> tuple[str, list[tuple[str, str, float]]]:
    """
    Đọc bảng luồng từ Excel: sheet tên 'Sankey' (nếu có) hoặc sheet đầu tiên, có dòng
    tiêu đề gồm các cột Nguồn | Đích | Giá trị. Ô B1 có thể đặt sau nhãn 'Tiêu đề' ở A1.

    Returns:
        (tiêu đề, danh sách luồng)
    """
    from openpyxl import load_workbook
    from modules.ktnl.vnnum import norm_text

    def key(v) -> str:
        import unicodedata
        s = unicodedata.normalize("NFD", norm_text(str(v or "")).lower()).replace("đ", "d")
        return "".join(c for c in s if unicodedata.category(c) != "Mn").strip()

    wb = load_workbook(path, data_only=True, read_only=True)
    ws = next((w for w in wb.worksheets if key(w.title) == "sankey"), wb.worksheets[0])
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    title = ""
    head = None
    for r, row in enumerate(rows[:30]):
        cells = [key(c) for c in row]
        if cells and cells[0] in ("tieu de", "title") and len(row) > 1 and row[1]:
            title = str(row[1]).strip()
        ci = {}
        for c, v in enumerate(cells):
            if "src" not in ci and v in _HEAD_SRC:
                ci["src"] = c
            elif "dst" not in ci and v in _HEAD_DST:
                ci["dst"] = c
            elif "val" not in ci and v in _HEAD_VAL:
                ci["val"] = c
        if len(ci) == 3:
            head = (r, ci)
            break
    if head is None:
        raise SankeyError("Không tìm thấy dòng tiêu đề 'Nguồn | Đích | Giá trị'.")
    r0, ci = head
    edges = []
    for n, row in enumerate(rows[r0 + 1:], r0 + 2):
        get = lambda k: row[ci[k]] if ci[k] < len(row) else None  # noqa: E731
        s, t, v = get("src"), get("dst"), get("val")
        if (s is None or str(s).strip() == "") and (t is None or str(t).strip() == ""):
            continue
        if v is None or str(v).strip() == "":
            continue
        try:
            v = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
        except (TypeError, ValueError):
            raise SankeyError(f"Dòng {n}: giá trị '{v}' không phải số.") from None
        if v < 0:
            raise SankeyError(f"Dòng {n}: không cho phép số âm.")
        if v > 0:
            edges.append((s, t, v))
    if not edges:
        raise SankeyError("Bảng luồng không có dòng nào có giá trị > 0.")
    return title, edges


def write_template(path: str) -> str:
    """Tạo file Excel mẫu bảng luồng cho người dùng điền."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Sankey"
    ws.append(["Tiêu đề", "Sơ đồ dòng năng lượng (TOE/năm)"])
    ws.append([])
    ws.append(["Nguồn", "Đích", "Giá trị"])
    for c in ws[3]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    sample = [("Điện", "Xưởng sản xuất", 820), ("Điện", "Văn phòng", 60),
              ("Dầu DO", "Xưởng sản xuất", 120), ("Dầu DO", "Lò hơi", 240),
              ("Xưởng sản xuất", "Hữu ích", 690), ("Xưởng sản xuất", "Tổn thất", 250),
              ("Văn phòng", "Hữu ích", 45), ("Văn phòng", "Tổn thất", 15),
              ("Lò hơi", "Hữu ích", 180), ("Lò hơi", "Tổn thất", 60)]
    for row in sample:
        ws.append(list(row))
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 34
    ws.column_dimensions["C"].width = 12
    ws["E3"] = "Mỗi dòng là một luồng. Cột được tự xếp theo thứ tự nguồn → đích;"
    ws["E4"] = "luồng chỉ được nối hai cột liền nhau (thêm nút trung gian nếu cần)."
    wb.save(path)
    return path
