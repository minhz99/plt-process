"""Nghiệm thu biểu đồ KTNL (TC8-TC12)."""
from __future__ import annotations

import os

import matplotlib
import pytest
from matplotlib import font_manager

matplotlib.use("Agg")

from modules.ktnl import charts  # noqa: E402
from modules.ktnl.calc import regress  # noqa: E402


@pytest.fixture()
def figs(monkeypatch):
    """Bắt fig qua charts._save rồi gọi bản gốc."""
    caught = []
    orig = charts._save

    def spy(fig, outdir, name, **kw):
        caught.append(fig)
        return orig(fig, outdir, name, **kw)

    monkeypatch.setattr(charts, "_save", spy)
    return caught


# TC8
@pytest.mark.parametrize("v,exp", [(5560, (6000, 1500)), (3650, (4000, 1000)),
                                   (100, (100, 25))])
def test_tc8_nice_ylim(v, exp):
    top, step = charts.nice_ylim(v)
    assert top == pytest.approx(exp[0]) and step == pytest.approx(exp[1])


def test_tc8_nice_ylim_small():
    top, step = charts.nice_ylim(0.37)
    assert top == pytest.approx(0.4) and step == pytest.approx(0.1)


@pytest.mark.parametrize("v", [0, None, -5, "abc"])
def test_tc8_nice_ylim_invalid(v):
    assert charts.nice_ylim(v) == (4.0, 1.0)


def test_tc8_nice_ylim_boundary_exact_step():
    # vmax đúng bằng bội của bước: không được vượt thêm một nấc
    top, step = charts.nice_ylim(4000)
    assert top == pytest.approx(4000) and step == pytest.approx(1000)
    top, step = charts.nice_ylim(4001)
    assert top >= 4001


# TC9
def test_tc9_bars_by_period(tmp_path, figs):
    path = charts.bars_by_period(
        str(tmp_path), "bp", ["Năm 2023", "Năm 2024", "Năm 2025", "01-08/2026"],
        [3650, 5560, 5450, 2750], unit="TOE", ylabel="Năng lượng")
    assert os.path.exists(path)
    fig = figs[0]
    ax = fig.axes[0]
    assert ax.get_ylim() == (0, 6000)
    assert list(ax.get_yticks()) == [0, 1500, 3000, 4500, 6000]
    fig.canvas.draw()
    assert [t.get_text() for t in ax.get_yticklabels()] == [
        "0", "1.500", "3.000", "4.500", "6.000"]
    assert matplotlib.colors.same_color(ax.get_facecolor(), charts.PLOT_BG)
    cols = [matplotlib.colors.to_hex(p.get_facecolor()).upper() for p in ax.patches]
    assert cols == ["#4F81BD", "#C0504D", "#9BBB59", "#8064A2"]
    lab = ax.yaxis.label
    assert lab.get_text() == "TOE"
    assert lab.get_fontweight() in ("bold", 700)
    assert lab.get_rotation() == 90
    assert fig.patch.get_linewidth() > 0
    assert matplotlib.colors.same_color(fig.patch.get_edgecolor(), charts.FRAME_COLOR)


def test_tc9_no_unit_uses_ylabel(tmp_path, figs):
    charts.bars_by_period(str(tmp_path), "bp2", ["a", "b"], [1, 2], ylabel="Chỉ tiêu")
    assert figs[0].axes[0].yaxis.label.get_text() == "Chỉ tiêu"


# TC10
def test_tc10_bars_by_month(tmp_path, figs):
    s = [("Năm 2024", [100 * (i + 1) for i in range(12)]),
         ("Năm 2025", [90 * (i + 1) for i in range(12)])]
    path = charts.bars_by_month(str(tmp_path), "bm", s, ylabel="Điện", unit="MWh")
    assert os.path.exists(path)
    ax = figs[0].axes[0]
    t = list(ax.get_yticks())
    assert len(t) == 5 and t[0] == 0
    d = [t[i + 1] - t[i] for i in range(4)]
    assert all(x == pytest.approx(d[0]) for x in d)
    assert ax.yaxis.label.get_text() == "MWh"
    assert figs[0].patch.get_linewidth() > 0


def test_tc10_all_none(tmp_path, figs):
    charts.bars_by_month(str(tmp_path), "bm0", [("A", [None] * 12)], unit="x")
    assert figs[0].axes[0].get_ylim() == (0, 4)


# TC11
def test_tc11_other_charts(tmp_path, figs):
    d = str(tmp_path)
    p1 = charts.lines_by_month(d, "l", [("A", [1, 2, 3] + [None] * 9)], ylabel="Y", unit="u")
    reg = regress(list(range(1, 11)), [2 * x + 1 for x in range(1, 11)], "TOE")
    p2 = charts.scatter_baseline(d, "s", reg, ylabel="TOE", y_unit="TOE")
    reg.excluded = [{"index": 3, "x": 50.0, "y": 400.0, "residual": 1, "period": "Năm 2024",
                     "month": 4}]
    p3 = charts.scatter_baseline(d, "s2", reg, ylabel="TOE", y_unit="TOE")
    p4 = charts.pies_by_period(d, "pp", ["Năm 2024", "Năm 2025"],
                               [[1, 2, 3], [2, 2, 2]], ["bt", "cd", "td"])
    p5 = charts.pie_share(d, "ps", ["a", "b"], [1, 2])
    p6 = charts.bar_and_line(d, "bl", ["a", "b"], [100, 200], [1, 2],
                             bar_label="B", bar_unit="u", line_label="L")
    for p in (p1, p2, p3, p4, p5, p6):
        assert os.path.exists(p)
    assert len(figs) >= 5          # pies_by_period có thể không qua _save
    for f in figs:
        assert f.patch.get_linewidth() > 0


def test_tc11_scatter_axis_covers_excluded(tmp_path, figs):
    reg = regress(list(range(1, 11)), [2 * x + 1 for x in range(1, 11)], "T")
    reg.excluded = [{"index": 0, "x": 5.0, "y": 900.0, "residual": 1, "period": None,
                     "month": None}]
    charts.scatter_baseline(str(tmp_path), "s3", reg)
    ax = figs[0].axes[0]
    assert ax.get_ylim()[1] >= 900


# TC12
def test_tc12_font(tmp_path):
    names = {f.name for f in font_manager.fontManager.ttflist}
    if "Times New Roman" not in names:
        pytest.skip("Không có Times New Roman")
    charts.bars_by_period(str(tmp_path), "f", ["a"], [1])
    assert "Times New Roman" in matplotlib.rcParams["font.family"]


# TC9 (khung pies_by_period, kiểm trực tiếp qua Figure.savefig)
def test_tc9_pies_by_period_frame(tmp_path, monkeypatch):
    from matplotlib.colors import same_color
    from matplotlib.figure import Figure
    calls = []
    orig = Figure.savefig

    def spy(self, *a, **kw):
        calls.append((self, kw))
        return orig(self, *a, **kw)

    monkeypatch.setattr(Figure, "savefig", spy)
    path = charts.pies_by_period(str(tmp_path), "pf", ["Năm 2024", "Năm 2025"],
                                 [[1, 2, 3], [2, 2, 2]], ["bt", "cd", "td"])
    assert os.path.exists(path)
    assert len(calls) == 1
    fig, kw = calls[0]
    assert same_color(kw["edgecolor"], charts.FRAME_COLOR)
    assert fig.patch.get_linewidth() > 0
    assert same_color(fig.patch.get_edgecolor(), charts.FRAME_COLOR)
