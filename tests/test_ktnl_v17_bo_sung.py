"""Nghiệm thu 1.7.0: các tiêu chí còn lại (nhận xét, lề biểu đồ, giao diện, file nhập)."""
from __future__ import annotations

import io
import re
from pathlib import Path

import matplotlib
import openpyxl
import pytest
from docx import Document

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.text import Text  # noqa: E402

from modules.ktnl import charts, gp_workbook, noi_vi, remarks, xlsx_template  # noqa: E402
from modules.ktnl.calc import regress  # noqa: E402
from modules.ktnl.docx_kit import BASE_DOCX, DocBuilder  # noqa: E402
from modules.ktnl.gen_dlnl import generate_dlnl  # noqa: E402
from modules.ktnl.loader_dlnl import Period, load_dlnl  # noqa: E402
from modules.ktnl.loader_gp import load_gp  # noqa: E402
from modules.ktnl.localize import Context, current_state  # noqa: E402
from tests.test_ktnl_draft_ui import needs_node, run  # noqa: E402
from tests.test_ktnl_gp_layouts import make_client, post  # noqa: E402
from tests.test_ktnl_gp_workbook import IDS  # noqa: E402
from tests import test_ktnl_v17 as v17  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
figs = v17.figs


# ══════════════════════ biểu đồ ══════════════════════

LONG = "Năng lượng tiêu thụ quy đổi của toàn bộ Công ty"


@pytest.mark.parametrize("draw", [
    lambda d: charts.bars_by_period(d, "a", ["x", "y"], [1, 9_000_000], ylabel=LONG, unit="kWh"),
    lambda d: charts.lines_by_month(d, "b", [("x", list(range(12)))], ylabel=LONG, unit="TOE"),
    lambda d: charts.scatter_baseline(d, "c", regress([1, 2, 3], [2, 4, 7], "T"), ylabel=LONG),
    lambda d: charts.bar_and_line(d, "e", ["x", "y"], [1, 2], [3, 4], bar_label=LONG,
                                  line_label="Chi phí")])
def test_chart_margins_balanced(tmp_path, figs, draw):
    draw(str(tmp_path))
    fig = figs[0]
    canvas = FigureCanvasAgg(fig)          # ảnh đã đóng nên gắn lại canvas để đo
    canvas.draw()
    r = canvas.get_renderer()
    boxes = [ax.get_tightbbox(r) for ax in fig.axes]
    left = min(b.x0 for b in boxes)
    right = fig.bbox.width - max(b.x1 for b in boxes)
    assert left >= -0.5 and right >= -0.5
    if len(fig.axes) > 1:                          # hai trục: khung vẽ ở chính giữa
        pos = fig.axes[0].get_position()
        assert pos.x0 == pytest.approx(1 - pos.x1, abs=0.01)
    else:
        assert abs(left - right) <= 0.02 * fig.bbox.width


@pytest.mark.parametrize("xs,ys", [
    ([5, 5, 5], [1, 2, 3]), ([1, 2, 3], [4, 4, 4]), ([], []), ([1, 2], [3, 5]),
    ([1e9, 2e9, 3e9], [4e9, 5e9, 7e9]), ([1e-4, 2e-4, 3e-4], [2e-4, 3e-4, 5e-4])])
def test_scatter_edge_cases(tmp_path, xs, ys):
    path = charts.scatter_baseline(str(tmp_path), "s", regress(xs, ys, "T"))
    assert Path(path).stat().st_size > 0


def test_pie_small_slices_do_not_overlap(tmp_path, figs):
    charts.pie_share(str(tmp_path), "p", ["a", "b", "c", "d"], [1, 2, 3, 94])
    fig = figs[0]
    canvas = FigureCanvasAgg(fig)          # ảnh đã đóng nên gắn lại canvas để đo
    canvas.draw()
    r = canvas.get_renderer()
    # chỉ đo khung chữ: khung của Annotation còn gộp cả đường dẫn
    boxes = [(t.get_text(), Text.get_window_extent(t, r))
             for t in fig.axes[0].texts if t.get_text()]
    assert {t for t, _b in boxes} == {"1,0%", "2,0%", "3,0%", "94,0%"}
    for i, (a, x) in enumerate(boxes):
        for b, y in boxes[i + 1:]:
            assert not x.overlaps(y), (a, b)


def test_pies_skip_empty_period(tmp_path):
    path = charts.pies_by_period(str(tmp_path), "p", ["a", "b"], [[None, 0], [1, 2]], ["x", "y"])
    assert Path(path).exists()


# ══════════════════════ nhận xét ══════════════════════

Y = [Period(f"Năm {y}", y) for y in (2022, 2023, 2024)]


@pytest.mark.parametrize("vals,expect", [
    ((10, 20, 30), "tăng liên tục"), ((30, 20, 10), "giảm liên tục"),
    ((100, 101, 100), "ổn định"), ((10, 30, 20), "tăng đến năm 2023 rồi giảm"),
    ((30, 10, 20), "giảm đến năm 2023 rồi tăng"), ((30, 10, 0), "không còn phát sinh"),
    ((None, 10, 20), "2023 - 2024")])
def test_trend_direction(vals, expect):
    text = remarks.yearly_trend("điện năng", "kWh", Y,
                                {p.label: v for p, v in zip(Y, vals)})
    assert expect in text
    assert len(re.findall(r"\d+(?:,\d+)?%", text)) <= 1


def test_partial_period_compares_same_months():
    prev = Period("Năm 2024", 2024)
    now = Period("01 - 08/2025", 2025, 8, True)
    qty = {(prev.label, m): 100 for m in range(1, 13)}
    qty.update({(now.label, m): 110 for m in range(1, 9)})   # thấp hơn cả năm trước
    text = remarks.partial_compare("điện năng", "kWh", now, prev, qty)
    assert "tăng" in text and "giảm" not in text
    note = remarks.sec_note("Mức sử dụng", "điện", "kWh/tấn", [prev, now],
                            {prev.label: 10.0, now.label: 8.0})
    assert "cùng kỳ" not in note


def test_each_remark_has_at_most_one_number(tmp_path):
    src = xlsx_template.write_dlnl_template(str(tmp_path / "d.xlsx"))
    out = str(tmp_path / "o.docx")
    generate_dlnl(src, out, workdir=str(tmp_path / "w"))
    notes = [p.text for p in Document(out).paragraphs if p.text.startswith("Nhận xét:")]
    assert len(notes) >= 5
    for text in notes:
        rest = re.sub(r"(?:\d\d - )?\d\d/20\d\d|\d+ tháng đầu năm|[Tt]háng \d+(?:(?:, | và )\d+)*|\b20\d\d\b", "", text)
        assert len(re.findall(r"\d+(?:[.,]\d+)*", rest)) <= 1, text
        assert not re.search(r"\d\s*(kWh|MWh|triệu|tấn|TOE)\b", rest), text


def test_version_co2_and_template_loads_clean(tmp_path):
    res = make_client().get("/api/ktnl/health")
    assert res.get_json()["version"] == "1.12.0"
    assert xlsx_template.CO2_ELEC == 0.6187
    assert load_dlnl(xlsx_template.write_dlnl_template(str(tmp_path / "d.xlsx"))).warnings == []
    assert load_gp(xlsx_template.write_gp_template(str(tmp_path / "g.xlsx"))).warnings == []


# ══════════════════════ giao diện ══════════════════════

@needs_node
def test_js_dlnl_form_without_option_elements():
    out = run("""
        const gone = ['ktnl_chapter_material','ktnl_chapter_energy','ktnl_include_tariff',
                      'ktnl_update_fields','ktnl_sec_term','ktnl_with_excel'];
        const real = document.getElementById;
        document.getElementById = id => gone.includes(id) ? null : real(id);
        ktnlFiles.dlnl = {name: 'a.xlsx'};
        const f = ktnlFormData('dlnl');
        return {error: f.error || null, keys: f.fd.parts.map(p => p[0])};
    """)
    assert out == {"error": None, "keys": ["file", "with_excel"]}


@needs_node
def test_js_selection_payload():
    out = run("""
        ktnlPicks = [{id: 'thu-vien', name: 'A'}];
        const lib = JSON.parse(ktnlSelectionPayload());
        ktnlFiles.gp = {name: 'g.xlsx'};
        ktnlSel = [{index: 1, key: 'noi-vi', locked: true, checked: true, narr: 'auto'},
                   {index: 2, key: 'k2', checked: false, narr: 'auto'},
                   {index: 3, key: 'k3', checked: true, narr: 'none'}];
        ktnlSelToggle(0, false);
        ktnlSelMove(2, -1); ktnlSelMove(1, -1);
        return {lib, file: JSON.parse(ktnlSelectionPayload())};
    """)
    assert out["lib"] == [{"src": "library", "id": "thu-vien", "narr": None}]
    assert [x["key"] for x in out["file"]] == ["noi-vi", "k3"]
    assert all(x["src"] == "excel" for x in out["file"])


# ══════════════════════ file nhập số liệu và GP1 ══════════════════════

def test_inputs_blank_yellow_with_example(tmp_path):
    wb = openpyxl.load_workbook(gp_workbook.build_workbook(IDS, str(tmp_path / "a.xlsx")))
    plt = wb["_PLT"]
    n = 0
    for r in range(3, plt.max_row + 1):
        kind, static = plt.cell(r, 1).value, plt.cell(r, 4).value
        if kind not in ("nhap", "info"):
            continue
        sheet, coord = static.rsplit("!", 1)
        cell = wb[sheet.strip("'")][coord]
        assert cell.value is None, static
        assert cell.fill.fill_type == "solid" and cell.fill.fgColor.rgb.endswith(("FF00", "FF99",
                                                                                  "F2CC", "FFCC")), \
            (static, cell.fill.fgColor.rgb)
        assert cell.comment and "Ví dụ" in cell.comment.text, static
        n += 1
    assert n > 10


def test_renamed_solution_still_matched_by_row(tmp_path):
    p = gp_workbook.build_workbook(IDS, str(tmp_path / "a.xlsx"))
    wb = openpyxl.load_workbook(p)
    wb["Tong hop"]["C6"] = "Tên do người dùng đặt lại"
    wb.save(p)
    data = load_gp(p)
    s = next(s for s in data.solutions if s.name == "Tên do người dùng đặt lại")
    assert s.entry_id == IDS[0]


def test_noi_vi_images_override_and_missing(tmp_path, monkeypatch):
    from PIL import Image
    first, second = tmp_path / "noi_vi", tmp_path / "rieng"
    first.mkdir()
    second.mkdir()
    monkeypatch.setattr(noi_vi, "IMAGE_DIRS", (str(first), str(second)))
    files = [f for b in noi_vi.load()["blocks"] if b["t"] == "img" for f in b["files"]]
    warning = noi_vi.image_warning()
    assert warning and all(f in warning for f in files) and "\n" not in warning
    for f in files:
        Image.new("RGB", (40, 30), "white").save(second / f)
    assert noi_vi.image_warning() is None
    d = load_gp(xlsx_template.write_gp_template(str(tmp_path / "g.xlsx")))
    s = noi_vi.ensure_first(d, list(d.solutions))
    b = DocBuilder(7, BASE_DOCX)
    noi_vi.write(b, d, s, "7.2")
    assert b.n_figures == 9
    assert "Chèn ảnh" not in b.doc.element.body.xpath("string(.)")
    assert max(len(t.findall(".//{*}drawing")) for t in b.doc.element.body.findall("{*}tbl")) == 3


@pytest.mark.parametrize("cat", ["khi-nen", "bom", "quat", "nhiet", "lanh", "chieu-sang", "dien",
                                 "nlmt", "khac"])
def test_current_state_every_category(cat):
    ctx = Context(name="x", company="Công ty Giả", category=cat,
                  facts=[f"Thông số {i}: {i} kW" for i in range(1, 9)])
    text = current_state([], ctx)[0]["text"]
    assert text.startswith("Qua quá trình khảo sát, đơn vị Kiểm toán ghi nhận ")
    assert "thông số 6 6 kW" in text and "thông số 7" not in text
    assert current_state([], Context(name="x", category=cat))[0]["t"] == "ph"


def test_old_wording_gone_and_ignore_rules():
    for f in ("modules/ktnl/gen_gp.py", "modules/ktnl/localize.py",
              "static/ktnl-template/gp_narrative.json"):
        assert "đoàn kiểm toán" not in (ROOT / f).read_text(encoding="utf-8").lower(), f
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ignore.index("!static/ktnl-template/gp_calc.xlsx") > ignore.index("*.xlsx")
    assert "static/ktnl-template/noi_vi_rieng/" in ignore


def test_inspect_locks_noi_vi_first(tmp_path):
    src = xlsx_template.write_gp_template(str(tmp_path / "g.xlsx"))
    res = post(make_client(), "inspect", files={"file": (io.BytesIO(Path(src).read_bytes()).read(),
                                                        "g.xlsx")}, form={"kind": "gp"})
    sols = res.get_json()["solutions"]
    assert sols[0]["locked"] and not any(s["locked"] for s in sols[1:])


# bảng phụ: nguyên cả bảng, đổi một ô (còn X/Y), đổi hết thì hết cảnh báo
@pytest.mark.parametrize("sid", ["khi-nen-05---bt-bdk-cho-cum-2-mnk",
                                 "khi-nen-giai-nhiet-dau-mnk",
                                 "bom-05---thay-dong-co-phu-hop-voi-nang-suat",
                                 "khac-11---thay-dong-co-phu-hop-voi-nang-suat"])
def test_sample_table_warning(tmp_path, sid):
    p = gp_workbook.build_workbook([sid], str(tmp_path / "a.xlsx"))
    wb = openpyxl.load_workbook(p)
    plt = wb["_PLT"]
    cells = [plt.cell(r, 4).value for r in range(3, plt.max_row + 1)
             if plt.cell(r, 1).value == "mau"]
    examples = {plt.cell(r, 4).value: plt.cell(r, 6).value for r in range(3, plt.max_row + 1)
                if plt.cell(r, 1).value == "mau"}
    cells = [c for c in cells if str(examples[c] if examples[c] is not None else "").strip()]
    total = len(cells)
    assert total > 1

    def sample_notes():
        return [w for w in load_gp(p).warnings if "số ví dụ" in w]

    def change(refs):
        for ref in refs:
            sheet, coord = ref.rsplit("!", 1)
            cell = wb[sheet.strip("'")][coord]
            cell.value = (cell.value or 0) + 12345
        wb.save(p)

    notes = sample_notes()
    assert len(notes) == 1 and notes[0].startswith("Giải pháp 2 ")
    assert notes[0].endswith("Bảng phụ còn nguyên số ví dụ.")
    change(cells[:1])
    notes = sample_notes()
    assert len(notes) == 1 and notes[0].startswith("Giải pháp 2 ")
    assert notes[0].endswith(f"Bảng phụ còn {total - 1}/{total} ô giữ số ví dụ.")
    assert "còn nguyên số ví dụ" not in notes[0]
    change(cells[1:])
    assert sample_notes() == []
