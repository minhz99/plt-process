# -*- coding: utf-8 -*-
"""
Vẽ biểu đồ cho phần Dữ liệu năng lượng bằng matplotlib, xuất ảnh PNG.

Hình thức bám theo biểu đồ trong báo cáo mẫu: nền vùng vẽ màu xám rất nhạt, viền
và lưới xám nhẹ, chú giải nằm trên (biểu đồ tròn: phía dưới), nhãn trục đứng gồm hai dòng (tên in đậm, đơn vị in
nghiêng trong ngoặc), nhãn trục ngang đặt ở cuối trục. Chữ dùng font chân cùng
hệ với báo cáo.
"""
from __future__ import annotations

import math
import os
import textwrap
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

from modules.ktnl.vnnum import is_num, vn_num

DPI = 220
# Kích thước hình tính bằng inch, đúng bằng bề rộng sẽ chèn vào Word.
# Nhờ vậy cỡ chữ khai báo ở đây chính là cỡ chữ nhìn thấy trên trang in.
SIZE_SINGLE = (6.10, 2.30)      # 15,5 cm
SIZE_PAIR = (3.11, 2.25)        # 7,9 cm
SIZE_PIE = (3.11, 2.35)

# Bảng màu Office cổ điển, trùng với biểu đồ trong báo cáo mẫu.
PALETTE = ["#4F81BD", "#C0504D", "#9BBB59", "#8064A2", "#4BACC6", "#F79646"]
TIER_COLORS = {"bt": "#1F4E79", "cd": "#C0504D", "td": "#9BBB59"}
MARKERS = ["^", "o", "D", "s", "v", "*"]

PLOT_BG = "#F7F7F7"
GRID_COLOR = "#D9D9D9"
EDGE_COLOR = AXIS_COLOR = FRAME_COLOR = "#BFBFBF"   # mọi đường viền
TEXT_COLOR = "#404040"
Y_LEVELS = 5                                  # số mức trên trục Y của biểu đồ cột
NICE_MANTISSA = (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)

FS_TICK = 10.5
FS_LABEL = 11.5
FS_LEGEND = 10.5
FS_MIN = 8.5                    # cỡ chữ nhỏ nhất khi phải thu nhãn dài
MARGIN_IN = 0.06                # khoảng trắng ngoài cùng của hình

_FONT_READY = False


# bật khi chỉ cần văn bản (bản nháp): không tạo biểu đồ
_NO_DRAW: ContextVar[bool] = ContextVar("ktnl_no_draw", default=False)


@contextmanager
def no_draw():
    """Trong khối này các hàm vẽ trả chuỗi rỗng và không tạo figure."""
    token = _NO_DRAW.set(True)
    try:
        yield
    finally:
        _NO_DRAW.reset(token)


# bộ lọc chữ cho nhãn, tiêu đề biểu đồ (báo cáo KTNL đổi từ ngữ theo ngành)
_TEXT_FILTER: ContextVar = ContextVar("ktnl_text_filter", default=None)
_LABEL_ARGS = ("xlabel", "ylabel", "title", "bar_label", "line_label")


@contextmanager
def text_filter(fn):
    """Trong khối này nhãn và tiêu đề biểu đồ đi qua `fn` trước khi vẽ."""
    token = _TEXT_FILTER.set(fn)
    try:
        yield
    finally:
        _TEXT_FILTER.reset(token)


def _drawable(fn):
    """Bỏ qua việc vẽ khi đang ở trong no_draw()."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if _NO_DRAW.get():
            return ""
        loc = _TEXT_FILTER.get()
        if loc is not None:
            kwargs.update({k: loc(kwargs[k]) for k in _LABEL_ARGS if kwargs.get(k)})
        return fn(*args, **kwargs)
    return wrapper


def _setup_font():
    """Chọn font chân có đủ dấu tiếng Việt để khớp với chữ trong báo cáo."""
    global _FONT_READY
    if _FONT_READY:
        return
    _FONT_READY = True
    from matplotlib import font_manager
    have = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("Times New Roman", "Liberation Serif", "DejaVu Serif", "DejaVu Sans"):
        if name in have:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def _new_axes(size):
    """Tạo khung vẽ với nền và đường viền xám nhẹ."""
    _setup_font()
    fig, ax = plt.subplots(figsize=size, dpi=DPI)
    fig.patch.set_facecolor("white")
    ax.set_facecolor(PLOT_BG)
    _style_axes(ax)
    return fig, ax


def _style_axes(ax):
    """Bốn cạnh khung xám nhẹ, chữ trục xám đậm."""
    for side in ("top", "right", "bottom", "left"):
        ax.spines[side].set_visible(True)
        ax.spines[side].set_color(EDGE_COLOR)
        ax.spines[side].set_linewidth(0.8)
    ax.tick_params(labelsize=FS_TICK, length=2.5, width=0.7, color=AXIS_COLOR,
                   labelcolor=TEXT_COLOR, pad=2)


def _grid(ax, decimals: int = 0):
    """Kẻ lưới ngang và định dạng số trên trục đứng theo kiểu Việt Nam."""
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, decimals)))
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.6)
    ax.set_axisbelow(True)


def nice_ylim(vmax, levels: int = Y_LEVELS) -> tuple[float, float]:
    """
    Chọn đỉnh trục Y và bước chia "đẹp" để trục có đúng `levels` mức bắt đầu từ 0.

    Returns:
        tuple: (top, step), step = m·10^k nhỏ nhất (m thuộc NICE_MANTISSA) sao cho
        step ≥ vmax/(levels-1); top = step·(levels-1).
    """
    if not is_num(vmax) or vmax <= 0 or not math.isfinite(vmax):
        return 4.0, 1.0
    need = float(vmax) / (levels - 1)
    k = math.floor(math.log10(need))
    step = None
    for kk in (k - 1, k, k + 1):
        for m in NICE_MANTISSA:
            cand = m * 10.0 ** kk
            if cand >= need * (1 - 1e-9) and (step is None or cand < step):
                step = cand
    step = float(f"{step:.12g}")
    return float(f"{step * (levels - 1):.12g}"), step


def _tick_decimals(step: float) -> int:
    """Số chữ số thập phân tối thiểu để hiển thị đúng bước chia."""
    for d in range(0, 13):
        if abs(round(step, d) - step) <= 1e-9 * abs(step):
            return d
    return 12


def nice_range(lo: float, hi: float, pad: float = 0.10,
               ticks: int = 5) -> tuple[float, float, list[float]]:
    """
    Khoảng trục bám theo dữ liệu: nới `pad` mỗi phía, mốc chia "đẹp" nằm trong khoảng.

    Giới hạn không làm tròn để điểm dữ liệu nằm giữa khung. Dữ liệu không âm thì
    bỏ các mốc âm.
    """
    lo, hi = float(lo), float(hi)
    span = hi - lo
    if span <= max(abs(lo), abs(hi)) * 1e-9:
        span = abs(lo) * 0.1 or 1.0
        low, high = lo - span, hi + span
    else:
        low, high = lo - pad * span, hi + pad * span
    need = (high - low) / max(1, ticks)
    k = math.floor(math.log10(need))
    step = next(m * 10.0 ** k for m in (1, 2, 2.5, 5, 10, 20)
                if m * 10.0 ** k >= need * (1 - 1e-9))
    marks = [float(f"{i * step:.12g}")
             for i in range(math.ceil(low / step), math.floor(high / step) + 1)]
    if lo >= 0:
        marks = [v for v in marks if v >= 0]
    return low, high, marks


def _zero_axis(ax, values, decimals: int = 0) -> bool:
    """
    Trục Y từ 0 với 5 mức chia đều; đỉnh dữ liệu không chạm khung.

    Returns:
        bool: False khi có giá trị âm (giữ cách tự chia trục).
    """
    nums = [float(v) for v in values if is_num(v)]
    if any(v < 0 for v in nums):
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, decimals)))
        return False
    top, step = nice_ylim(max(nums) * 1.04 if nums else 0)
    ax.set_ylim(0, top)
    ax.set_yticks([i * step for i in range(Y_LEVELS)])
    dec = max(decimals, _tick_decimals(step))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, dec)))
    return True


def _bar_y_axis(ax, values, *, unit: str = "", ylabel: str = "", decimals: int = 0):
    """Trục Y của biểu đồ cột: 5 mức chia đều từ 0, tiêu đề trục là đơn vị in đậm."""
    _zero_axis(ax, values, decimals)
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_ylabel(unit or ylabel, fontweight="bold", rotation=90, fontsize=FS_LABEL,
                  color=TEXT_COLOR)


def _frame(fig):
    """Khung viền xám bao quanh toàn bộ hình."""
    fig.patch.set_edgecolor(FRAME_COLOR)
    fig.patch.set_linewidth(1.0)


def _ylabel(ax, name: str, unit: str = ""):
    """
    Ghi nhãn trục đứng thành hai dòng: tên in đậm và đơn vị in nghiêng.

    matplotlib không cho trộn đậm và nghiêng trong một nhãn nên tên là chú thích
    neo vào mép trái của nhãn đơn vị.
    """
    if not name:
        return
    if not unit:
        ax.set_ylabel(name, fontsize=FS_LABEL, fontweight="bold", color=TEXT_COLOR)
        return
    ax.set_ylabel(f"({unit})", fontsize=FS_LABEL - 1.5, style="italic", color=TEXT_COLOR)
    ax.annotate(name, xy=(0, 0.5), xycoords=ax.yaxis.label, xytext=(-1.5, 0),
                textcoords="offset points", rotation=90, ha="right", va="center",
                fontsize=FS_LABEL, fontweight="bold", color=TEXT_COLOR,
                annotation_clip=False)


def _xlabel_end(ax, text: str):
    """Ghi nhãn trục ngang ở cuối trục, như cách trình bày của báo cáo mẫu."""
    if text:
        ax.set_xlabel(text, fontsize=FS_LABEL, fontweight="bold", loc="right",
                      color=TEXT_COLOR)


def _legend_top(ax, ncol: int, handles=None, labels=None):
    """Ghi nhận chú giải nằm ngang phía trên vùng vẽ; được đặt khi chốt bố cục."""
    if handles is None:
        handles, labels = ax.get_legend_handles_labels()
    ax.figure._ktnl_legend = (handles, labels, max(1, ncol))


def _fig_legend(fig, handles, labels, ncol: int, *, loc: str, y: float,
                size: float = FS_LEGEND):
    """Chú giải canh giữa hình; rộng quá 96% thì giảm số cột rồi giảm cỡ chữ."""
    renderer = fig.canvas.get_renderer()
    while True:
        leg = fig.legend(handles, labels, loc=loc, bbox_to_anchor=(0.5, y), ncol=ncol,
                         frameon=False, fontsize=size, labelcolor=TEXT_COLOR,
                         handlelength=1.0, handleheight=0.9, columnspacing=1.2,
                         borderpad=0.1, borderaxespad=0.0, handletextpad=0.4)
        box = leg.get_window_extent(renderer)
        if box.width <= 0.96 * fig.bbox.width or (ncol <= 1 and size <= 6):
            return box
        leg.remove()
        if ncol > 1:
            ncol -= 1
        else:
            size -= 0.5


def _fit_text(fig, text, limit: float, *, vertical: bool):
    """Thu cỡ chữ (rồi xuống dòng) để chữ không dài quá `limit` điểm ảnh."""
    renderer = fig.canvas.get_renderer()

    def length():
        box = text.get_window_extent(renderer)
        return box.height if vertical else box.width

    raw = text.get_text()
    while length() > limit and text.get_fontsize() > FS_MIN:
        text.set_fontsize(max(FS_MIN, text.get_fontsize() - 0.5))
    width = len(raw)
    while length() > limit and width > 8:
        width = int(width * 0.8)
        text.set_text(textwrap.fill(raw, width))


def _layout(fig):
    """
    Bố cục biểu đồ có trục: tiêu đề, chú giải, vùng vẽ từ trên xuống; khoảng trắng
    ngoài cùng bên trái và bên phải bằng nhau, tính theo bề rộng nhãn trục thật.

    Hai trục đứng thì lấy phần nhãn rộng hơn cho cả hai bên để khung vẽ ở chính giữa.
    """
    width, height = fig.bbox.width, fig.bbox.height
    margin = MARGIN_IN * fig.dpi
    renderer = fig.canvas.get_renderer()
    top = height - margin

    title = getattr(fig, "_ktnl_title", "")
    if title:
        t = fig.text(0.5, top / height, title, ha="center", va="top", fontsize=FS_LABEL,
                     color=TEXT_COLOR)
        _fit_text(fig, t, width - 2 * margin, vertical=False)
        top = t.get_window_extent(renderer).y0 - margin
    legend = getattr(fig, "_ktnl_legend", None)
    if legend:
        top = _fig_legend(fig, *legend, loc="upper center", y=top / height).y0 - margin

    main = fig.axes[0]
    fig.subplots_adjust(left=0.18, right=0.9, bottom=0.2, top=top / height)
    avail = top - margin - 0.42 * fig.dpi          # chừa chỗ cho số và nhãn trục ngang
    for ax in fig.axes:
        for text in [ax.yaxis.label] + [c for c in ax.texts if c.get_rotation() == 90]:
            if text.get_text():
                _fit_text(fig, text, avail, vertical=True)
        if ax.xaxis.label.get_text():
            _fit_text(fig, ax.xaxis.label, 0.75 * width, vertical=False)

    plot_top = top
    for _ in range(3):
        fig.canvas.draw()
        pos = main.get_window_extent()
        boxes = [ax.get_tightbbox(renderer) for ax in fig.axes]
        left = pos.x0 - min(b.x0 for b in boxes)
        right = max(b.x1 for b in boxes) - pos.x1
        below = pos.y0 - min(b.y0 for b in boxes)
        above = max(0.0, max(b.y1 for b in boxes) - pos.y1)
        if len(fig.axes) > 1:
            left = right = max(left, right)
        plot_top = top - above
        fig.subplots_adjust(left=(margin + left) / width,
                            right=1 - (margin + right) / width,
                            bottom=(margin + below) / height, top=plot_top / height)


def _save(fig, outdir: str, name: str) -> str:
    """Chốt bố cục, lưu hình ra PNG và trả về đường dẫn."""
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"{name}.png")
    if not getattr(fig, "_ktnl_fixed", False):     # biểu đồ tròn, phân tán đã tự bố cục
        _layout(fig)
    _frame(fig)
    fig.savefig(path, dpi=DPI, facecolor=fig.get_facecolor(),
                edgecolor=fig.patch.get_edgecolor())
    plt.close(fig)
    return path


def auto_scale(values, unit: str) -> tuple[float, str]:
    """
    Đổi đơn vị cho dễ đọc khi số quá lớn.

    Ví dụ kWh đổi sang MWh khi giá trị lớn nhất vượt 100.000, giống biểu đồ
    tiêu thụ điện trong báo cáo mẫu.
    """
    nums = [abs(v) for v in values if is_num(v)]
    top = max(nums) if nums else 0
    if unit.lower() == "kwh" and top >= 100000:
        return 0.001, "MWh"
    return 1.0, unit


# ══════════════════════ Các loại biểu đồ ══════════════════════

@_drawable
def bars_by_month(outdir: str, name: str, series: list[tuple[str, list]], *,
                  ylabel: str = "", unit: str = "", title: str = "", pair: bool = False,
                  decimals: int = 0, scale: float = 1.0) -> str:
    """
    Biểu đồ cột nhóm theo tháng, mỗi kỳ một màu.

    Args:
        series: Danh sách (nhãn kỳ, 12 giá trị theo tháng; None nếu thiếu).
        scale: Hệ số nhân khi đổi đơn vị, ví dụ 0,001 để đổi kWh sang MWh.
    """
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    n = max(1, len(series))
    width = 0.78 / n
    xs = range(12)
    all_ys: list = []
    for i, (label, vals) in enumerate(series):
        ys = [v * scale if is_num(v) else 0 for v in (list(vals) + [None] * 12)[:12]]
        all_ys.extend(ys)
        ax.bar([x + i * width - 0.39 + width / 2 for x in xs], ys, width,
               label=label, color=PALETTE[i % len(PALETTE)], edgecolor=EDGE_COLOR,
               linewidth=0.6, zorder=3)
    ax.set_xticks(list(xs))
    ax.set_xticklabels([str(m) for m in range(1, 13)])
    ax.set_xlim(-0.6, 11.6)
    _bar_y_axis(ax, all_ys, unit=unit, ylabel=ylabel, decimals=decimals)
    _xlabel_end(ax, "Tháng")
    fig._ktnl_title = title
    if len(series) > 1:
        _legend_top(ax, len(series))
    return _save(fig, outdir, name)


@_drawable
def bars_by_period(outdir: str, name: str, labels: list[str], values: list, *,
                   ylabel: str = "", unit: str = "", title: str = "", pair: bool = False,
                   decimals: int = 0, scale: float = 1.0) -> str:
    """Biểu đồ cột theo kỳ, mỗi kỳ một màu như báo cáo mẫu."""
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    ys = [v * scale if is_num(v) else 0 for v in values]
    ax.bar(labels, ys, color=[PALETTE[i % len(PALETTE)] for i in range(len(ys))],
           width=0.45, edgecolor=EDGE_COLOR, linewidth=0.6, zorder=3)
    _bar_y_axis(ax, ys, unit=unit, ylabel=ylabel, decimals=decimals)
    fig._ktnl_title = title
    return _save(fig, outdir, name)


def _draw_pie(ax, values: list[float], colors: list[str], fontsize: float):
    """
    Vẽ hình tròn: lát từ 10% ghi phần trăm bên trong; lát nhỏ hơn ghi bên ngoài.

    Returns:
        tuple: (các lát, danh sách (góc giữa, chữ phần trăm) cần đặt bên ngoài).
    """
    wedges = ax.pie(values, colors=colors[: len(values)], startangle=90, counterclock=False,
                    shadow=False,
                    wedgeprops={"linewidth": 0.6, "edgecolor": EDGE_COLOR})[0]
    total = sum(values)
    outside = []
    for wedge, v in zip(wedges, values):
        if v <= 0:
            continue
        pct = v / total * 100
        mid = math.radians((wedge.theta1 + wedge.theta2) / 2)
        text = vn_num(pct, 1) + "%"
        if pct >= 10:
            ax.text(0.62 * math.cos(mid), 0.62 * math.sin(mid), text, ha="center",
                    va="center", color="white", fontweight="bold", fontsize=fontsize)
        else:
            outside.append((mid, text))
    return wedges, outside


def _pie_outside(fig, pies: list, fontsize: float):
    """
    Đặt giới hạn trục chung cho mọi hình tròn (cùng đường kính) và xếp nhãn ngoài
    theo từng bên, đẩy theo chiều dọc để không đè nhau.

    Args:
        pies: [(ax, [(góc, chữ)])].

    Returns:
        list: các nhãn ngoài đã tạo.
    """
    notes = []
    any_out = any(out for _ax, out in pies)
    xlim, ylim = (1.5, 1.45) if any_out else (1.08, 1.08)
    for ax, _out in pies:
        ax.set_xlim(-xlim, xlim)
        ax.set_ylim(-ylim, ylim)
        ax.set_aspect("equal", adjustable="box")
    if not any_out:
        return notes
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    for ax, out in pies:
        if not out:
            continue
        probe = ax.text(0, 0, "0,0%", fontsize=fontsize)
        box = probe.get_window_extent(renderer)
        probe.remove()
        unit = ax.get_window_extent().height / (2 * ylim)      # điểm ảnh / đơn vị dữ liệu
        gap = box.height / unit * 1.08
        for side in (1, -1):
            items = sorted(((1.22 * math.sin(a), a, t) for a, t in out
                            if (1 if math.cos(a) >= 0 else -1) == side), reverse=True)
            ys = [y for y, _a, _t in items]
            for i in range(1, len(ys)):
                ys[i] = min(ys[i], ys[i - 1] - gap)
            if ys and ys[-1] < -ylim + gap / 2:
                ys[-1] = -ylim + gap / 2
                for i in range(len(ys) - 2, -1, -1):
                    ys[i] = max(ys[i], ys[i + 1] + gap)
            for y, (_y, a, text) in zip(ys, items):
                # ở phía trên hình tròn, chữ được kéo vào gần để hình không bị thu nhỏ
                x = side * max(0.55, math.sqrt(max(0.0, 1.15 ** 2 - y * y)))
                notes.append(ax.annotate(
                    text, xy=(math.cos(a), math.sin(a)), xytext=(x, y),
                    ha="left" if side > 0 else "right", va="center",
                    fontsize=fontsize, color=TEXT_COLOR, annotation_clip=False,
                    arrowprops={"arrowstyle": "-", "color": "#A6A6A6",
                                "linewidth": 0.6, "shrinkA": 1, "shrinkB": 0}))
    return notes


@_drawable
def pie_share(outdir: str, name: str, labels: list[str], values: list, *,
              corner: str = "", title: str = "", pair: bool = True,
              colors: list[str] | None = None) -> str:
    """
    Biểu đồ tròn tỷ trọng kèm phần trăm, chú giải phía dưới.

    Args:
        corner: Chữ ghi ở góc trên bên phải, thường là nhãn kỳ số liệu.
    """
    _setup_font()
    pairs = [(l, float(v)) for l, v in zip(labels, values) if is_num(v) and v > 0]
    fig = plt.figure(figsize=SIZE_PIE if pair else SIZE_SINGLE, dpi=DPI)
    fig.patch.set_facecolor("white")
    fig._ktnl_fixed = True
    if not pairs:
        return _save(fig, outdir, name)
    renderer = fig.canvas.get_renderer()
    height = fig.bbox.height
    margin = MARGIN_IN * fig.dpi
    top = height - margin
    heads = []
    if corner:
        heads.append(fig.text(1 - margin / fig.bbox.width, top / height, corner, ha="right",
                              va="top", fontsize=FS_LABEL, fontweight="bold",
                              color=TEXT_COLOR))
        top = heads[-1].get_window_extent(renderer).y0 - margin / 2
    if title:
        t = fig.text(0.5, top / height, title, ha="center", va="top", fontsize=FS_LABEL,
                     color=TEXT_COLOR)
        _fit_text(fig, t, fig.bbox.width - 2 * margin, vertical=False)
        top = t.get_window_extent(renderer).y0 - margin / 2
    ax = fig.add_axes((0, 0, 1, 1))
    wedges, outside = _draw_pie(ax, [v for _l, v in pairs], colors or PALETTE, FS_TICK)
    box = _fig_legend(fig, wedges, [l for l, _v in pairs],
                      2 if len(pairs) == 4 else min(3, len(pairs)),
                      loc="lower center", y=margin / height, size=FS_LEGEND - 1)
    bottom = box.y1 + margin
    ax.set_position((0.0, bottom / height, 1.0, (top - bottom) / height))
    _pie_outside(fig, [(ax, outside)], FS_TICK - 1)
    return _save(fig, outdir, name)


@_drawable
def lines_by_month(outdir: str, name: str, series: list[tuple[str, list]], *,
                   ylabel: str = "", unit: str = "", title: str = "", pair: bool = False,
                   decimals: int = 0, scale: float = 1.0) -> str:
    """Biểu đồ đường theo tháng, mỗi kỳ một màu và một dạng điểm đánh dấu."""
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    all_ys: list = []
    for i, (label, vals) in enumerate(series):
        ys = [v * scale if is_num(v) else None for v in (list(vals) + [None] * 12)[:12]]
        all_ys.extend(ys)
        ax.plot(range(1, 13), ys, marker=MARKERS[i % len(MARKERS)], markersize=5,
                markeredgecolor=EDGE_COLOR, markeredgewidth=0.6,
                linewidth=1.4, label=label, color=PALETTE[i % len(PALETTE)], zorder=3)
    ax.set_xticks(range(1, 13))
    ax.set_xticklabels([str(m) for m in range(1, 13)])
    ax.set_xlim(0.4, 12.6)
    _zero_axis(ax, all_ys, decimals)
    ax.grid(axis="y", color=GRID_COLOR, linewidth=0.6)
    ax.set_axisbelow(True)
    _ylabel(ax, ylabel, unit)
    _xlabel_end(ax, "Tháng")
    fig._ktnl_title = title
    if len(series) > 1:
        _legend_top(ax, len(series))
    return _save(fig, outdir, name)


@_drawable
def bar_and_line(outdir: str, name: str, labels: list[str], bars: list, line: list, *,
                 bar_label: str = "", bar_unit: str = "", line_label: str = "",
                 line_unit: str = "", title: str = "", pair: bool = False,
                 bar_dec: int = 0, line_dec: int = 0, bar_scale: float = 1.0) -> str:
    """Biểu đồ kết hợp cột và đường, dùng cho tiêu thụ kèm chi phí."""
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    ys = [v * bar_scale if is_num(v) else 0 for v in bars]
    ax.bar(labels, ys, color=PALETTE[0], edgecolor=EDGE_COLOR, linewidth=0.6, width=0.45,
           zorder=3, label=f"{bar_label} ({bar_unit})" if bar_unit else bar_label)
    _bar_y_axis(ax, ys, unit=bar_unit, ylabel=bar_label, decimals=bar_dec)
    ax2 = ax.twinx()
    _style_axes(ax2)
    ax2.set_facecolor("none")
    line_ys = [v if is_num(v) else None for v in line]
    ax2.plot(labels, line_ys, color=PALETTE[1], marker="o", markersize=5,
             markeredgecolor=EDGE_COLOR, markeredgewidth=0.6, linewidth=1.4, zorder=4,
             label=f"{line_label} ({line_unit})" if line_unit else line_label)
    ax2.set_ylabel(f"{line_label} ({line_unit})" if line_unit else line_label,
                   fontsize=FS_LABEL - 1, fontweight="bold", color=TEXT_COLOR)
    _zero_axis(ax2, line_ys, line_dec)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    _legend_top(ax, 2, h1 + h2, l1 + l2)
    fig._ktnl_title = title
    return _save(fig, outdir, name)


def _free_corner(fig, ax, box_text, points: list, order: list) -> bool:
    """Đặt khung chữ vào góc đầu tiên không đè lên điểm và đường nào."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    pixels = ax.transData.transform(points) if points else []
    radius = 4.0 * fig.dpi / 72
    for right, up in order:
        box_text.set_position((0.965 if right else 0.035, 0.945 if up else 0.055))
        box_text.set_ha("right" if right else "left")
        box_text.set_va("top" if up else "bottom")
        box_text.update_bbox_position_size(renderer)
        box = box_text.get_bbox_patch().get_window_extent(renderer)
        if not any(box.x0 - radius <= x <= box.x1 + radius
                   and box.y0 - radius <= y <= box.y1 + radius for x, y in pixels):
            return True
    return False


@_drawable
def scatter_baseline(outdir: str, name: str, reg, *, xlabel: str = "Tổng sản lượng",
                     x_unit: str = "", ylabel: str = "", y_unit: str = "",
                     title: str = "", pair: bool = False) -> str:
    """
    Biểu đồ phân tán kèm đường cơ sở.

    Hai trục bám theo khoảng dữ liệu; phương trình và R² đặt trong khung ở góc còn
    trống; điểm bị loại vẽ dấu x xám và có chú giải.
    """
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    exc = getattr(reg, "excluded", []) or []
    used = ax.scatter(reg.xs, reg.ys, s=26, marker="D", color=PALETTE[0],
                      edgecolors=EDGE_COLOR, linewidths=0.6, zorder=3)
    line_x, line_y, fitted = [], [], None
    if reg.ok and reg.xs:
        x0, x1 = min(reg.xs), max(reg.xs)
        line_x = [x0 + (x1 - x0) * i / 200 for i in range(201)]
        line_y = [reg.a * x + reg.c for x in line_x]
        fitted = ax.plot([x0, x1], [line_y[0], line_y[-1]], color="#C00000",
                         linewidth=1.5, zorder=4)[0]
    dropped = None
    if exc:
        dropped = ax.scatter([e["x"] for e in exc], [e["y"] for e in exc], s=30, marker="x",
                             color="#7F7F7F", linewidths=1.1, zorder=3)
        keys = [(used, "Điểm số liệu"), (fitted, "Đường cơ sở"), (dropped, "Điểm bị loại")]
        keys = [(h, l) for h, l in keys if h is not None]
        _legend_top(ax, len(keys), [h for h, _l in keys], [l for _h, l in keys])

    xs = [float(v) for v in list(reg.xs) + [e["x"] for e in exc]]
    ys = [float(v) for v in list(reg.ys) + [e["y"] for e in exc]]
    all_y = ys + (line_y[:1] + line_y[-1:])
    ticks = 5
    while True:
        xlo, xhi, xmarks = (nice_range(min(xs), max(xs), ticks=ticks) if xs
                            else (0.0, 1.0, [0.0, 1.0]))
        xdec = _tick_decimals(xmarks[1] - xmarks[0]) if len(xmarks) > 1 else 0
        long_x = max((len(vn_num(v, xdec)) for v in xmarks), default=0) > 10
        if ticks <= 2 or not long_x or len(xmarks) <= 4:
            break
        ticks -= 1
    ylo, yhi, ymarks = nice_range(min(all_y), max(all_y)) if all_y else (0.0, 1.0, [0.0, 1.0])

    def apply_y(low, high, marks):
        ax.set_ylim(low, high)
        ax.set_yticks(marks)
        dec = _tick_decimals(marks[1] - marks[0]) if len(marks) > 1 else 0
        _grid(ax, dec)

    ax.set_xlim(xlo, xhi)
    ax.set_xticks(xmarks)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, xdec)))
    apply_y(ylo, yhi, ymarks)
    _ylabel(ax, ylabel or reg.name, y_unit)
    _xlabel_end(ax, f"{xlabel} ({x_unit})" if x_unit else xlabel)
    fig._ktnl_title = title
    _layout(fig)
    fig._ktnl_fixed = True

    if fitted is not None:
        r2 = vn_num(reg.r2, 4) if is_num(reg.r2) else "-"
        eq = ax.text(0.965, 0.055, f"{reg.equation()}\nR² = {r2}", transform=ax.transAxes,
                     ha="right", va="bottom", fontsize=FS_TICK - (1.5 if pair else 0),
                     fontweight="bold", color="#1F3864", zorder=5, gid="ktnl-eq",
                     multialignment="left",
                     bbox=dict(boxstyle="square,pad=0.35", fc="white", ec=EDGE_COLOR,
                               lw=0.8))
        points = list(zip(xs, ys)) + list(zip(line_x, line_y))
        rising = reg.a >= 0
        order = ([(True, False), (False, True), (False, False), (True, True)] if rising
                 else [(False, False), (True, True), (True, False), (False, True)])
        if not _free_corner(fig, ax, eq, points, order):
            # không góc nào trống: nới trần trục Y thêm đúng chỗ cho khung chữ
            box = eq.get_bbox_patch().get_window_extent(fig.canvas.get_renderer())
            share = min(0.6, box.height / ax.get_window_extent().height + 0.12)
            high = ylo + (max(all_y) - ylo) / (1 - share)
            step = ymarks[1] - ymarks[0] if len(ymarks) > 1 else (high - ylo) / 4
            while (high - ylo) / step > 8:
                step *= 2
            marks = [float(f"{i * step:.12g}")
                     for i in range(math.ceil(ylo / step), math.floor(high / step) + 1)]
            if min(all_y) >= 0:
                marks = [v for v in marks if v >= 0]
            apply_y(ylo, high, marks)
            _free_corner(fig, ax, eq, points, [(False, True), (True, True)])
    return _save(fig, outdir, name)


@_drawable
def pies_by_period(outdir: str, name: str, periods: list[str], shares: list[list],
                   labels: list[str], *, colors: list[str] | None = None) -> str:
    """
    Nhiều biểu đồ tròn cạnh nhau, mỗi kỳ một hình, chung một chú giải.

    Báo cáo mẫu trình bày tỷ trọng điện ba giá của tất cả các kỳ trong một hình.
    Kỳ không có số liệu được bỏ qua; hàng cuối thiếu ô thì canh giữa.

    Args:
        periods: Nhãn kỳ, ghi phía trên từng hình tròn.
        shares: Mỗi kỳ một danh sách giá trị theo thứ tự `labels`.
    """
    _setup_font()
    n0 = max(1, len(periods))
    nrow0 = (n0 + min(n0, 4) - 1) // min(n0, 4)
    fig = plt.figure(figsize=(SIZE_SINGLE[0], 1.75 * nrow0 + 0.45), dpi=DPI)
    fig.patch.set_facecolor("white")
    items = []
    for period, share in zip(periods, shares):
        vals = [float(v) if is_num(v) and v > 0 else 0.0 for v in share]
        if sum(vals):
            items.append((period, vals))
    if items:
        n = len(items)
        ncol = n if n <= 4 else (3 if n <= 6 else 4)
        nrow = (n + ncol - 1) // ncol
        height = fig.bbox.height
        margin = MARGIN_IN * fig.dpi
        head = 0.22 * fig.dpi                     # chỗ cho nhãn kỳ phía trên mỗi hình
        axes = [fig.add_axes((0, 0, 0.1, 0.1)) for _ in items]
        pies, wedges = [], None
        for ax, (period, vals) in zip(axes, items):
            w, outside = _draw_pie(ax, vals, colors or PALETTE, FS_TICK - 1.5)
            ax.set_title(period, fontsize=FS_TICK, fontweight="bold", pad=2,
                         color=TEXT_COLOR)
            pies.append((ax, outside))
            wedges = wedges or w
        box = _fig_legend(fig, wedges, labels, len(labels), loc="lower center",
                          y=margin / height, size=FS_LEGEND - 0.5)
        bottom = box.y1 + margin
        cell_h = (height - margin - bottom) / nrow
        inset = 0.0                               # chừa đều hai mép cho nhãn ngoài
        for _ in range(8):
            cell_w = (1 - 2 * inset) / ncol
            for i, ax in enumerate(axes):
                row, col = divmod(i, ncol)
                in_row = min(ncol, n - row * ncol)
                x = inset + (col + (ncol - in_row) / 2) * cell_w
                y = height - margin - (row + 1) * cell_h
                ax.set_position((x, y / height, cell_w, (cell_h - head) / height))
            notes = _pie_outside(fig, pies, FS_TICK - 2)
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            boxes = [t.get_window_extent(renderer) for t in notes]
            over = max((max(margin / 2 - b.x0, b.x1 - (fig.bbox.width - margin / 2))
                        for b in boxes), default=0)
            if over <= 0:
                break
            inset += over / fig.bbox.width + 0.002
            for t in notes:
                t.remove()
        else:
            _pie_outside(fig, pies, FS_TICK - 2)
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"{name}.png")
    _frame(fig)
    fig.savefig(path, dpi=DPI, facecolor="white", edgecolor=fig.patch.get_edgecolor())
    plt.close(fig)
    return path
