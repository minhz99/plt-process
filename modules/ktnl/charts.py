# -*- coding: utf-8 -*-
"""
Vẽ biểu đồ cho phần Dữ liệu năng lượng bằng matplotlib, xuất ảnh PNG.

Hình thức bám theo biểu đồ trong báo cáo mẫu: nền vùng vẽ màu xám nhạt, lưới
ngang, chú giải nằm trên, nhãn trục đứng gồm hai dòng (tên in đậm, đơn vị in
nghiêng trong ngoặc), nhãn trục ngang đặt ở cuối trục. Chữ dùng font chân cùng
hệ với báo cáo.
"""
from __future__ import annotations

import math
import os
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

PLOT_BG = "#E6E6E6"
GRID_COLOR = "#808080"
AXIS_COLOR = "#000000"
FRAME_COLOR = "#8C8C8C"
Y_LEVELS = 5                                  # số mức trên trục Y của biểu đồ cột
NICE_MANTISSA = (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)

FS_TICK = 10.5
FS_LABEL = 11.5
FS_LEGEND = 10.5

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


def _drawable(fn):
    """Bỏ qua việc vẽ khi đang ở trong no_draw()."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if _NO_DRAW.get():
            return ""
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
    """Tạo khung vẽ với nền và đường viền giống biểu đồ của báo cáo mẫu."""
    _setup_font()
    fig, ax = plt.subplots(figsize=size)
    fig.patch.set_facecolor("white")
    ax.set_facecolor(PLOT_BG)
    for side in ("top", "right", "bottom", "left"):
        ax.spines[side].set_color(AXIS_COLOR)
        ax.spines[side].set_linewidth(0.8)
    ax.tick_params(labelsize=FS_TICK, length=2.5, width=0.7, color=AXIS_COLOR, pad=2)
    return fig, ax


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
    for d in range(0, 7):
        if abs(round(step, d) - step) < 1e-9 * max(1.0, abs(step)):
            return d
    return 6


def _bar_y_axis(ax, values, *, unit: str = "", ylabel: str = "", decimals: int = 0):
    """
    Trục Y của biểu đồ cột: 5 mức chia đều từ 0, tiêu đề trục là đơn vị in đậm.

    Có giá trị âm thì giữ cách tự chia trục cũ.
    """
    nums = [float(v) for v in values if is_num(v)]
    if all(v >= 0 for v in nums):
        top, step = nice_ylim(max(nums) if nums else 0)
        ax.set_ylim(0, top)
        ax.set_yticks([i * step for i in range(Y_LEVELS)])
        dec = max(decimals, _tick_decimals(step))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, dec)))
        ax.grid(axis="y", color=GRID_COLOR, linewidth=0.6)
        ax.set_axisbelow(True)
    else:
        _grid(ax, decimals)
    ax.set_ylabel(unit or ylabel, fontweight="bold", rotation=90, fontsize=FS_LABEL)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(FRAME_COLOR)


def _frame(fig):
    """Khung viền xám bao quanh toàn bộ hình."""
    fig.patch.set_edgecolor(FRAME_COLOR)
    fig.patch.set_linewidth(1.0)


def _ylabel(ax, name: str, unit: str = ""):
    """
    Ghi nhãn trục đứng thành hai dòng: tên in đậm và đơn vị in nghiêng.

    Nhãn được vẽ ở bước lưu hình, sau khi đã chốt vị trí vùng vẽ, để không đè
    lên số trên trục. matplotlib không cho trộn đậm và nghiêng trong một nhãn
    nên phải dùng hai đối tượng chữ riêng.
    """
    if not name:
        return
    if not unit:
        ax.set_ylabel(name, fontsize=FS_LABEL, fontweight="bold", labelpad=6)
        return
    ax.set_ylabel("")
    ax._ktnl_ylabel = (name, unit)


def _draw_ylabels(fig):
    """Vẽ nhãn trục đứng hai dòng theo toạ độ hình, sau khi đã chốt bố cục."""
    for ax in fig.axes:
        info = getattr(ax, "_ktnl_ylabel", None)
        if not info:
            continue
        name, unit = info
        box = ax.get_position()
        y = (box.y0 + box.y1) / 2
        fig.text(0.013, y, name, rotation=90, ha="left", va="center",
                 fontsize=FS_LABEL, fontweight="bold")
        fig.text(0.050, y, f"({unit})", rotation=90, ha="left", va="center",
                 fontsize=FS_LABEL - 1.5, style="italic")


def _xlabel_end(ax, text: str):
    """Ghi nhãn trục ngang ở cuối trục, như cách trình bày của báo cáo mẫu."""
    if text:
        ax.set_xlabel(text, fontsize=FS_LABEL, fontweight="bold", loc="right")


def _legend_top(ax, ncol: int):
    """Đặt chú giải nằm ngang phía trên vùng vẽ."""
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=max(1, ncol),
              frameon=False, fontsize=FS_LEGEND, handlelength=1.0,
              handleheight=0.9, columnspacing=1.2, borderpad=0.1,
              handletextpad=0.4)


def _left_for(unit: str, pair: bool) -> float | None:
    """Chọn lề trái đủ rộng cho nhãn trục đứng hai dòng."""
    if not unit:
        return None
    return 0.26 if pair else 0.155


def _save(fig, outdir: str, name: str, *, left: float | None = None) -> str:
    """Lưu hình ra PNG và trả về đường dẫn."""
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"{name}.png")
    fig.tight_layout(pad=0.35)
    if left is not None:
        fig.subplots_adjust(left=left)
    _draw_ylabels(fig)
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
               label=label, color=PALETTE[i % len(PALETTE)], zorder=3)
    ax.set_xticks(list(xs))
    ax.set_xticklabels([str(m) for m in range(1, 13)])
    ax.set_xlim(-0.6, 11.6)
    _bar_y_axis(ax, all_ys, unit=unit, ylabel=ylabel, decimals=decimals)
    _xlabel_end(ax, "Tháng")
    if title:
        ax.set_title(title, fontsize=FS_LABEL)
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
           width=0.45, zorder=3)
    _bar_y_axis(ax, ys, unit=unit, ylabel=ylabel, decimals=decimals)
    if title:
        ax.set_title(title, fontsize=FS_LABEL)
    return _save(fig, outdir, name)


@_drawable
def pie_share(outdir: str, name: str, labels: list[str], values: list, *,
              corner: str = "", title: str = "", pair: bool = True,
              colors: list[str] | None = None) -> str:
    """
    Biểu đồ tròn tỷ trọng: phần trăm in trắng bên trong, chú giải phía dưới.

    Args:
        corner: Chữ ghi ở góc trên bên phải, thường là nhãn kỳ số liệu.
    """
    _setup_font()
    pairs = [(l, float(v)) for l, v in zip(labels, values) if is_num(v) and v > 0]
    fig, ax = plt.subplots(figsize=SIZE_PIE if pair else SIZE_SINGLE)
    fig.patch.set_facecolor("white")
    if not pairs:
        ax.axis("off")
        return _save(fig, outdir, name)
    wedges, _texts, autotexts = ax.pie(
        [v for _l, v in pairs],
        autopct=lambda p: vn_num(p, 1) + "%",
        colors=colors or PALETTE[: len(pairs)],
        startangle=90, counterclock=False, shadow=True,
        textprops={"fontsize": FS_TICK},
        wedgeprops={"linewidth": 0.6, "edgecolor": "white"})
    for t in autotexts:
        t.set_color("white")
        t.set_fontweight("bold")
    ax.axis("equal")
    if corner:
        ax.text(1.0, 1.08, corner, transform=ax.transAxes, ha="right", va="bottom",
                fontsize=FS_LABEL, fontweight="bold")
    ax.legend(wedges, [l for l, _v in pairs], loc="lower center",
              bbox_to_anchor=(0.5, -0.12), ncol=min(3, len(pairs)), frameon=False,
              fontsize=FS_LEGEND - 1, handlelength=1.0, columnspacing=1.0)
    if title:
        ax.set_title(title, fontsize=FS_LABEL)
    return _save(fig, outdir, name)


@_drawable
def lines_by_month(outdir: str, name: str, series: list[tuple[str, list]], *,
                   ylabel: str = "", unit: str = "", title: str = "", pair: bool = False,
                   decimals: int = 0, scale: float = 1.0) -> str:
    """Biểu đồ đường theo tháng, mỗi kỳ một màu và một dạng điểm đánh dấu."""
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    for i, (label, vals) in enumerate(series):
        ys = [v * scale if is_num(v) else None for v in (list(vals) + [None] * 12)[:12]]
        ax.plot(range(1, 13), ys, marker=MARKERS[i % len(MARKERS)], markersize=5,
                linewidth=1.4, label=label, color=PALETTE[i % len(PALETTE)], zorder=3)
    ax.set_xticks(range(1, 13))
    ax.set_xticklabels([str(m) for m in range(1, 13)])
    ax.set_xlim(0.4, 12.6)
    ax.set_ylim(bottom=0)
    _ylabel(ax, ylabel, unit)
    _xlabel_end(ax, "Tháng")
    _grid(ax, decimals)
    if title:
        ax.set_title(title, fontsize=FS_LABEL)
    if len(series) > 1:
        _legend_top(ax, len(series))
    return _save(fig, outdir, name, left=_left_for(unit, pair))


@_drawable
def bar_and_line(outdir: str, name: str, labels: list[str], bars: list, line: list, *,
                 bar_label: str = "", bar_unit: str = "", line_label: str = "",
                 line_unit: str = "", title: str = "", pair: bool = False,
                 bar_dec: int = 0, line_dec: int = 0, bar_scale: float = 1.0) -> str:
    """Biểu đồ kết hợp cột và đường, dùng cho tiêu thụ kèm chi phí."""
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    ys = [v * bar_scale if is_num(v) else 0 for v in bars]
    ax.bar(labels, ys, color=PALETTE[0], width=0.45, zorder=3,
           label=f"{bar_label} ({bar_unit})" if bar_unit else bar_label)
    _bar_y_axis(ax, ys, unit=bar_unit, ylabel=bar_label, decimals=bar_dec)
    ax2 = ax.twinx()
    ax2.set_facecolor("none")
    ax2.plot(labels, [v if is_num(v) else None for v in line], color=PALETTE[1],
             marker="o", markersize=5, linewidth=1.4, zorder=4,
             label=f"{line_label} ({line_unit})" if line_unit else line_label)
    ax2.set_ylabel(f"{line_label} ({line_unit})" if line_unit else line_label,
                   fontsize=FS_LABEL - 1, fontweight="bold")
    ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, line_dec)))
    ax2.tick_params(labelsize=FS_TICK)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="lower center", bbox_to_anchor=(0.5, 1.01),
              ncol=2, frameon=False, fontsize=FS_LEGEND, handlelength=1.2)
    if title:
        ax.set_title(title, fontsize=FS_LABEL)
    return _save(fig, outdir, name)


@_drawable
def scatter_baseline(outdir: str, name: str, reg, *, xlabel: str = "Tổng sản lượng",
                     x_unit: str = "", ylabel: str = "", y_unit: str = "",
                     title: str = "", pair: bool = False) -> str:
    """
    Biểu đồ phân tán kèm đường cơ sở.

    Phương trình và hệ số R² đặt trong khung ở góc dưới bên phải, giống cách
    Excel hiển thị nhãn đường xu thế trong báo cáo mẫu.
    """
    fig, ax = _new_axes(SIZE_PAIR if pair else SIZE_SINGLE)
    ax.scatter(reg.xs, reg.ys, s=26, marker="D", color=PALETTE[0],
               edgecolors="#2F5597", linewidths=0.4, zorder=3)
    if reg.ok and reg.xs:
        x0, x1 = min(reg.xs), max(reg.xs)
        pad = (x1 - x0) * 0.04 if x1 > x0 else 1
        ax.plot([x0 - pad, x1 + pad],
                [reg.a * (x0 - pad) + reg.c, reg.a * (x1 + pad) + reg.c],
                color="#C00000", linewidth=1.5, zorder=4)
        ax.text(0.98, 0.05, f"{reg.equation()}\nR² = {vn_num(reg.r2, 4)}",
                transform=ax.transAxes, ha="right", va="bottom",
                fontsize=FS_TICK, fontweight="bold", color="#1F3864",
                bbox=dict(boxstyle="square,pad=0.35", fc="white",
                          ec="#4F81BD", lw=0.9))
    exc = getattr(reg, "excluded", []) or []
    if exc:
        ax.scatter([e["x"] for e in exc], [e["y"] for e in exc], s=30, marker="x",
                   color="#7F7F7F", linewidths=1.0, zorder=3)
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)
    _ylabel(ax, ylabel or reg.name, y_unit)
    _xlabel_end(ax, f"{xlabel} ({x_unit})" if x_unit else xlabel)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: vn_num(v, 0)))
    _grid(ax, 0)
    if title:
        ax.set_title(title, fontsize=FS_LABEL)
    return _save(fig, outdir, name, left=_left_for(y_unit, pair))


@_drawable
def pies_by_period(outdir: str, name: str, periods: list[str], shares: list[list],
                   labels: list[str], *, colors: list[str] | None = None) -> str:
    """
    Nhiều biểu đồ tròn cạnh nhau, mỗi kỳ một hình, chung một chú giải.

    Báo cáo mẫu trình bày tỷ trọng điện ba giá của tất cả các kỳ trong một hình.

    Args:
        periods: Nhãn kỳ, ghi phía trên từng hình tròn.
        shares: Mỗi kỳ một danh sách giá trị theo thứ tự `labels`.
    """
    _setup_font()
    n = max(1, len(periods))
    ncol = min(n, 4)
    nrow = (n + ncol - 1) // ncol
    fig, axes = plt.subplots(nrow, ncol, figsize=(SIZE_SINGLE[0], 1.75 * nrow + 0.45),
                             squeeze=False)
    fig.patch.set_facecolor("white")
    colors = colors or PALETTE
    wedges = None
    for i in range(nrow * ncol):
        ax = axes[i // ncol][i % ncol]
        ax.axis("off")
        if i >= n:
            continue
        vals = [float(v) if is_num(v) and v > 0 else 0.0 for v in shares[i]]
        if not sum(vals):
            continue
        w, _t, auto = ax.pie(vals, colors=colors[: len(vals)], startangle=90,
                             counterclock=False, shadow=True,
                             autopct=lambda p: vn_num(p, 1) + "%" if p >= 3 else "",
                             pctdistance=0.62, textprops={"fontsize": FS_TICK - 1.5},
                             wedgeprops={"linewidth": 0.6, "edgecolor": "white"})
        for t in auto:
            t.set_color("white")
            t.set_fontweight("bold")
        ax.set_title(periods[i], fontsize=FS_TICK, fontweight="bold", pad=2)
        ax.axis("equal")
        wedges = wedges or w
    if wedges is not None:
        fig.legend(wedges, labels, loc="lower center", ncol=len(labels), frameon=False,
                   fontsize=FS_LEGEND - 0.5, handlelength=1.0, columnspacing=1.2)
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"{name}.png")
    fig.tight_layout(pad=0.3, rect=(0, 0.08, 1, 1))
    _frame(fig)
    fig.savefig(path, dpi=DPI, facecolor="white", edgecolor=fig.patch.get_edgecolor())
    plt.close(fig)
    return path
