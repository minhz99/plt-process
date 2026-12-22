"""Nội dung mẫu của thư viện GP TKNL không được mang tên thiết bị của công trình mẫu vào báo cáo."""
from __future__ import annotations

import pytest
from docx import Document

from modules.ktnl import gen_gp, narrative
from modules.ktnl.loader_gp import Block, Cellv, Row
from modules.ktnl.localize import (Context, current_state, facts_from_tech, localize,
                                   site_terms)

ITEMS = narrative.load().get("items", {})


def _texts(blocks):
    for b in blocks:
        if b["t"] == "b":
            yield from b["items"]
        elif b["t"] == "table":
            yield b["caption"]
            for r in b["rows"]:
                yield from r
        elif b["t"] != "ph":
            yield b.get("text", "")


def _ctx(rec):
    return Context(name="Lắp biến tần cho quạt hút bụi số 2", company="Công ty Thử Nghiệm",
                   location="Hệ thống quạt", title=rec.get("title", ""), index=3,
                   facts=["Công suất định mức: 45 kW"])


@pytest.mark.skipif(not ITEMS, reason="chưa có gp_narrative.json")
@pytest.mark.parametrize("key", sorted(ITEMS))
def test_library_has_no_site_terms(key):
    rec = ITEMS[key]
    ctx = _ctx(rec)
    blocks = current_state(rec["hien_trang"], ctx) + localize(rec["de_xuat"], ctx)
    left = [(t, site_terms(t)) for t in _texts(blocks) if site_terms(t)]
    assert not left


def test_site_terms_detects_codes_and_ignores_standards():
    assert "M2CWPR-U101" in site_terms("bơm M2CWPR-U101 chạy 95%")
    assert "AHU13" in site_terms("quạt AHU13")
    assert site_terms("Chiller 01, 02, 06 hoạt động")
    assert site_terms("Nhà máy Bắc Hội")
    assert not site_terms("Động cơ IE4 giảm CO2 theo IEC61000-3-2, đèn T8-36W 400W")


def test_title_and_company_replaced():
    ctx = Context(name="GP mới", company="Công ty XYZ",
                  title="Lắp biến tần cho bơm nước lạnh số 7")
    out = localize([{"t": "p", "text": "Đề xuất Công ty Cổ phần Vật tư - TKV thực hiện giải "
                                       "pháp: “Lắp biến tần điều khiển cho bơm nước lạnh số 7”."}],
                   ctx)
    assert out == [{"t": "p", "text": "Đề xuất Công ty XYZ thực hiện giải pháp: “GP mới”."}]


def test_current_state_drops_numbers_and_tables():
    ctx = Context(name="GP", index=2, facts=["Công suất: 10 kW"])
    blocks = [{"t": "p", "text": "Công ty dùng 11 bơm 170 kW. Bơm chạy liên tục."},
              {"t": "table", "caption": "Số đo", "header": [], "rows": [], "ncols": 1}]
    out = current_state(blocks, ctx)
    assert out[0]["t"] == "p"
    assert out[0]["text"].endswith("có thông số vận hành chính: công suất 10 kW.")
    assert out[1] == {"t": "p", "text": "Kết quả kiểm tra thực tế cho thấy bơm chạy liên tục."}
    assert out[-1]["t"] == "ph" and "giải pháp số 2" in out[-1]["text"]
    assert len(out) == 3


def test_facts_from_tech_takes_first_group():
    def row(label, unit, v, **kw):
        return Row(cells=[Cellv(1), Cellv(label), Cellv(unit), Cellv(v, 1)], **kw)
    tech = Block(kind="tech", rows=[
        Row(cells=[Cellv(None), Cellv("Thông tin vận hành")], is_group=True),
        row("công suất định mức", "kW", 45), row("ghi chú", "", "chạy 2 ca"),
        row("thời gian vận hành", "h/năm", 6000),
        Row(cells=[Cellv(None), Cellv("Kết quả")], is_group=True),
        row("điện tiết kiệm", "kWh/năm", 1000)])
    assert facts_from_tech(tech) == ["Công suất định mức: 45,0 kW",
                                     "Thời gian vận hành: 6.000,0 h/năm"]


@pytest.mark.skipif("bom-07---bt-cum-5-bom" not in ITEMS, reason="chưa có mẫu")
def test_report_uses_own_name_not_example_devices(tmp_path):
    out = tmp_path / "gp.docx"
    gen_gp.generate_gp(None, str(out), selection=[{"src": "library", "id": "bom-07---bt-cum-5-bom"}])
    text = "\n".join(p.text for p in Document(str(out)).paragraphs)
    for bad in ("M2CWPR", "Chiller V2", "11 bơm"):
        assert bad not in text


def test_catalog_names_have_no_site_terms():
    """Tên GP hiển thị ở danh sách thư viện và đưa vào báo cáo không mang thiết bị mẫu."""
    from modules.ktnl import catalog
    sols = catalog.load_catalog()["solutions"]
    left = [(e["id"], e["name"]) for e in sols if site_terms(e["name"])]
    assert not left
    names = {e["id"]: e["name"] for e in sols}
    if "khi-nen-08---bt-cho-1-mnk" in names:
        assert names["khi-nen-08---bt-cho-1-mnk"] == "Lắp biến tần điều khiển cho máy nén khí"
    # tìm theo tên gốc vẫn ra
    assert any(e["id"] == "bom-07---bt-cum-5-bom" for e in catalog.search("M2CWPR"))


@pytest.mark.skipif(not ITEMS, reason="chưa có gp_narrative.json")
@pytest.mark.parametrize("key", sorted(ITEMS))
def test_preview_and_title_have_no_site_terms(key):
    info = narrative.summary(key)
    assert not site_terms(info["title"])
    prev = narrative.preview(key, limit=100000)
    lines = (prev["hien_trang"] + "\n" + prev["de_xuat"]).splitlines()
    assert not [ln for ln in lines if site_terms(ln)]
