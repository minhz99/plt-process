"""Sơ đồ năng lượng, sơ đồ quy trình và biểu đồ quản lý năng lượng (matplotlib)."""
from __future__ import annotations

import os
import textwrap

from matplotlib.patches import FancyBboxPatch, Polygon

from modules.baocao_ktnl.ho_so import KHIA_CANH_QLNL
from modules.baocao_ktnl.mau_cau import COT_QLNL
from modules.ktnl import charts
from modules.ktnl.vnnum import is_num, vn_num

_W = 6.3


def _canvas(height: float):
    fig, ax = charts._new_axes((_W, height))
    ax.set_axis_off()
    ax.set_position([0, 0, 1, 1])
    ax.set_xlim(0, _W)
    ax.set_ylim(0, height)
    return fig, ax


def _box(ax, x, y, w, h, text, color, size=8.5, wrap=24):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.05",
                                linewidth=0.9, edgecolor=color, facecolor=color + "22"))
    lines = []
    for part in str(text).split("\n"):
        lines.extend(textwrap.wrap(part, wrap) or [""])
    ax.text(x + w / 2, y + h / 2, "\n".join(lines), ha="center", va="center", fontsize=size,
            color="#202020")


def so_do_nang_luong(outdir: str, nguon: list[tuple[str, float]],
                     he_thong: list[tuple[str, float]], don_vi: str = "kWh") -> str:
    """Nguồn bên trái, hệ thống bên phải, bề rộng dải nối tỷ lệ với lượng điện."""
    charts._setup_font()
    total_src = sum(v for _n, v in nguon)
    total_use = sum(v for _n, v in he_thong)
    base = max(total_src, total_use) or 1.0
    n = max(1, len(he_thong))
    height = max(2.6, 0.62 * n + 0.2)
    fig, ax = _canvas(height)
    slot = (height - 0.1) / n
    biggest = max((v for _n, v in he_thong), default=base) or base
    # độ dày dải ứng với 100%, không để dải lớn nhất tràn khỏi ô của nó
    flow_h = min(height * 0.7, slot * 0.9 * base / biggest)
    left_x, left_w, right_x, right_w = 0.08, 1.55, 4.3, 1.92

    # khối nguồn
    y = (height + flow_h) / 2
    starts = []
    for i, (name, value) in enumerate(nguon):
        h = max(0.6, flow_h * value / base)
        _box(ax, left_x, y - h, left_w, h, f"{name}\n{vn_num(value, 0)} {don_vi}",
             charts.PALETTE[0], size=10, wrap=20)
        starts.append(y)
        y -= h + 0.05
    cursor = (height + flow_h * total_use / base) / 2
    for i, (name, value) in enumerate(he_thong):
        thick = flow_h * value / base
        top_r = height - 0.05 - i * slot
        cy = top_r - slot / 2
        color = charts.PALETTE[(i + 1) % len(charts.PALETTE)]
        half = max(thick, 0.012) / 2
        x0, x1 = left_x + left_w, right_x
        xs = [x0 + (x1 - x0) * t / 30 for t in range(31)]
        ease = [3 * (t / 30) ** 2 - 2 * (t / 30) ** 3 for t in range(31)]
        y_from = cursor - thick / 2
        upper = [(x, y_from + (cy - y_from) * e + half) for x, e in zip(xs, ease)]
        lower = [(x, y_from + (cy - y_from) * e - half) for x, e in zip(xs, ease)]
        ax.add_patch(Polygon(upper + lower[::-1], closed=True, facecolor=color + "99",
                             edgecolor="none"))
        cursor -= thick
        pct = vn_num(value / base * 100, 1)
        _box(ax, right_x, cy - slot * 0.42, right_w, slot * 0.84,
             f"{name}\n{vn_num(value, 0)} {don_vi} ({pct}%)", color, size=9.5, wrap=28)
    path = os.path.join(outdir, "so_do_nang_luong.png")
    fig.savefig(path, dpi=charts.DPI)
    charts.plt.close(fig)
    return path


def _chu(value) -> str:
    if isinstance(value, list):
        return ", ".join(v for v in value if v)
    return value or ""


def so_do_quy_trinh(outdir: str, cong_doan: list[dict]) -> str:
    """Chuỗi khối công đoạn: đầu vào và năng lượng phía trái, đầu ra phía phải."""
    charts._setup_font()
    n = max(1, len(cong_doan))
    row = 0.78
    height = row * n + 0.1
    fig, ax = _canvas(height)
    for i, cd in enumerate(cong_doan):
        y = height - row * (i + 1) + 0.12
        left = "\n".join(t for t in (_chu(cd.get("dau_vao")),
                                     _chu(cd.get("nang_luong"))) if t)
        right = _chu(cd.get("dau_ra"))
        _box(ax, 2.25, y, 1.8, 0.52, cd.get("ten") or f"Công đoạn {i + 1}", charts.PALETTE[0],
             size=9, wrap=26)
        for text, x, a, b_ in ((left, 0.08, 1.93, 2.25), (right, 4.37, 4.05, 4.37)):
            if not text:
                continue
            text = "\n".join(textwrap.shorten(t, 60, placeholder="...") for t in text.split("\n"))
            _box(ax, x, y, 1.85, 0.52, text,
                 charts.PALETTE[2], size=7.5, wrap=32)
            ax.annotate("", xy=(b_, y + 0.26), xytext=(a, y + 0.26),
                        arrowprops={"arrowstyle": "->", "color": "#505050"})
        if i < n - 1:
            ax.annotate("", xy=(3.15, y - row + 0.52), xytext=(3.15, y),
                        arrowprops={"arrowstyle": "->", "color": "#202020", "lw": 1.3})
    path = os.path.join(outdir, f"so_do_quy_trinh_{id(cong_doan)}.png")
    fig.savefig(path, dpi=charts.DPI)
    charts.plt.close(fig)
    return path


def bieu_do_qlnl(outdir: str, muc: dict[str, int]) -> str:
    """Cột ngang mức 0..4 của sáu khía cạnh."""
    fig, ax = charts._new_axes((6.1, 2.4))
    values = [muc.get(k) if is_num(muc.get(k)) else 0 for k in KHIA_CANH_QLNL]
    ax.barh(range(len(values)), values, color=charts.PALETTE[0], height=0.6)
    ax.set_yticks(range(len(values)), COT_QLNL)
    ax.invert_yaxis()
    ax.set_xlim(0, 4.3)
    ax.set_xticks(range(5))
    ax.grid(axis="x", color=charts.GRID_COLOR, linewidth=0.6)
    ax.set_axisbelow(True)
    for i, v in enumerate(values):
        ax.text(v + 0.06, i, str(int(v)), va="center", fontsize=charts.FS_TICK)
    fig.tight_layout()
    path = os.path.join(outdir, "qlnl.png")
    fig.savefig(path, dpi=charts.DPI)
    charts.plt.close(fig)
    return path
