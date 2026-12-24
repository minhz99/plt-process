"""Đợt 2: gọi API, chạy lại, agent viec/nop, không khoá, đồng thời (TC1, TC11, TC12, TC19-TC23)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import requests

from modules.baocao_ktnl import ho_so, nguon, viec
from modules.baocao_ktnl.__main__ import main
from modules.ktnl import ai_assist
from tests.baocao_mau import (du_an_ai, ho_so_bo_luc, may_chu_gia, muc_trich, phan,
                              tra_loi_mau, tra_loi_noi_dung)

GOC = Path(__file__).resolve().parents[1]


@pytest.fixture
def may(monkeypatch, tmp_path):
    with may_chu_gia(monkeypatch, tmp_path) as m:
        yield m


@pytest.fixture
def khong_khoa(monkeypatch, tmp_path):
    monkeypatch.setattr(ai_assist, "SETTINGS_PATH", str(tmp_path / "khong-co.json"))
    for name in ("PLT_KTNL_AI_URL", "PLT_KTNL_AI_KEY", "PLT_KTNL_AI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    goi = []

    def cam(*a, **k):
        goi.append(a)
        raise AssertionError("không được gửi request")

    monkeypatch.setattr(requests, "post", cam)
    monkeypatch.setattr(requests, "get", cam)
    return goi


def _json(capsys, *argv):
    capsys.readouterr()
    code = main([*argv, "--json"])
    out = capsys.readouterr().out.strip()
    assert len(out.splitlines()) == 1, out
    return code, json.loads(out)


def test_tc1_rewrite_giu_payload_va_khong_thu_lai(may):
    may.tra_loi = lambda p: "đoạn mới"
    assert ai_assist.rewrite("T", "cũ", "cũ", []) == "đoạn mới"
    assert set(may.yeu_cau[0]) == {"model", "messages"}
    may.tra_loi = lambda p: 429
    with pytest.raises(ai_assist.AiError, match="giới hạn tần suất"):
        ai_assist.rewrite("T", "cũ", "cũ", [])
    assert len(may.yeu_cau) == 2


def test_tc12_429_roi_thanh_cong_va_json_boc_rao(may):
    replies = iter([429, 503, '```json\n{"a": 1}\n```'])
    may.tra_loi = lambda p: next(replies)
    assert viec.doc_json(ai_assist.chat([{"role": "user", "content": "x"}])) == {"a": 1}
    assert len(may.yeu_cau) == 3


def test_tc12_response_format_bi_400(may):
    may.tra_loi = lambda p: 400 if "response_format" in p else "{}"
    ai_assist.chat([], json_mode=True)
    ai_assist.chat([], json_mode=True)
    assert ["response_format" in p for p in may.yeu_cau] == [True, False, False]


@pytest.mark.parametrize("bad", ['{"a": NaN}', '{"a": Infinity}', "[1]", "không phải json", ""])
def test_tc12_json_sai_bi_tu_choi(bad):
    with pytest.raises(viec.KetQuaSai):
        viec.doc_json(bad)


def test_tc12_429_ba_lan_giu_goi_da_xong(may, tmp_path):
    folder = du_an_ai(tmp_path / "p")
    nguon.quet(folder)
    goi = viec.goi_viec(folder, "trich")
    assert len(goi) >= 2
    may.tra_loi = lambda p: tra_loi_mau(p) if len(may.yeu_cau) == 1 else 429
    kq = viec.chay_api(folder, goi)
    assert kq["xong"] == [goi[0].ma] and kq["dung_som"] == (len(goi) - 1 >= 3)
    assert len(may.yeu_cau) == 1 + 3 * min(3, len(goi) - 1)
    assert [g.ma for g in viec.goi_viec(folder, "trich")] == [g.ma for g in goi[1:]]


def test_tc12_ket_qua_sai_gui_lai_dung_mot_lan_roi_di_tiep(may, tmp_path):
    folder = du_an_ai(tmp_path / "p")
    nguon.quet(folder)
    goi = viec.goi_viec(folder, "trich")
    may.tra_loi = lambda p: "xin lỗi"
    kq = viec.chay_api(folder, goi)
    assert len(may.yeu_cau) == 2 * len(goi) and not kq["xong"]
    assert "Kết quả chưa đạt" in may.yeu_cau[1]["messages"][-1]["content"]
    assert ho_so.doc(folder)["thiet_bi"] == []


def test_tc12_401_dung_ngay(may, tmp_path):
    folder = du_an_ai(tmp_path / "p")
    nguon.quet(folder)
    may.tra_loi = lambda p: 401
    kq = viec.chay_api(folder, viec.goi_viec(folder, "trich"))
    assert kq["dung_som"] and len(may.yeu_cau) == 1


def test_tc11_hong_giua_chung_roi_chay_lai(may, tmp_path, monkeypatch):
    """Đứt khi ghi trạng thái (sau khi ghi hồ sơ): chạy lại không sinh hàng trùng."""
    folder = du_an_ai(tmp_path / "p")
    nguon.quet(folder)
    goi = viec.goi_viec(folder, "trich")
    that = viec._dat_trang_thai

    def dut(thu_muc, g, *a):
        if g.nhom == "thiet-bi":
            raise KeyboardInterrupt
        return that(thu_muc, g, *a)

    monkeypatch.setattr(viec, "_dat_trang_thai", dut)
    with pytest.raises(KeyboardInterrupt):
        viec.chay_api(folder, goi)
    monkeypatch.setattr(viec, "_dat_trang_thai", that)
    assert not Path(folder, "viec", ".khoa").exists()
    viec.chay_api(folder, viec.goi_viec(folder, "trich"))
    assert [t["p_dinh_muc_kw"] for t in ho_so.doc(folder)["thiet_bi"]] == [15, 22]


def test_tc11_chay_lai_khong_goi_ai(may, tmp_path, capsys):
    folder = du_an_ai(tmp_path / "p", so_anh=2)
    code, data = _json(capsys, "tu-dong", folder, "--khong-word")
    assert code == 0, data["loi"]
    assert may.yeu_cau and Path(data["path"]).is_file()
    truoc = ho_so_bo_luc(folder)
    may.yeu_cau.clear()
    assert _json(capsys, "tu-dong", folder, "--khong-word")[0] == 0
    assert may.yeu_cau == []
    assert ho_so_bo_luc(folder) == truoc


def test_tc19_api_va_agent_cung_ho_so(may, tmp_path, capsys):
    a = du_an_ai(tmp_path / "a" / "p", so_anh=2)
    b = str(tmp_path / "b" / "p")
    shutil.copytree(a, b)
    for lenh in ("trich", "anh", "viet"):
        code, data = _json(capsys, lenh, a)
        assert code == 0, data
    so_request = len(may.yeu_cau)
    ket_qua = tmp_path / "kq.json"
    for _vong in range(4):
        code, data = _json(capsys, "viec", b)
        assert code == 0
        if not data["goi"]:
            break
        for g in data["goi"]:
            goi = json.loads(Path(g["file"]).read_text(encoding="utf-8"))
            ket_qua.write_text(json.dumps(tra_loi_noi_dung(goi["chi_dan"], goi["du_lieu"])),
                               encoding="utf-8")
            code, out = _json(capsys, "nop", b, g["ma"], str(ket_qua))
            assert code == 0, out
    assert data["goi"] == [] and len(may.yeu_cau) == so_request      # agent không gọi API
    ha, hb = ho_so_bo_luc(a), ho_so_bo_luc(b)
    assert ha["thiet_bi"] and ha["anh"] and ha["van_ban"]
    assert ha == hb
    # chạy API trên hồ sơ agent đã làm: không còn gì để gửi
    for lenh in ("trich", "anh", "viet"):
        assert _json(capsys, lenh, b)[0] == 0
    assert len(may.yeu_cau) == so_request and ho_so_bo_luc(b) == hb


def test_tc20_khong_khoa(khong_khoa, tmp_path, capsys):
    folder = du_an_ai(tmp_path / "p", so_anh=1)
    os.rename(Path(folder, "anh", "anh0.png"), Path(folder, "anh", "may-bom.png"))
    for lenh in ("trich", "viet"):
        code, data = _json(capsys, lenh, folder)
        assert code == 1 and data["thieu_khoa"] and "viec" in data["loi"][0]
    assert main(["trich", folder]) == 1 and "nop" in capsys.readouterr().err
    for lenh in ("quet", "anh", "con-lai", "viec"):
        assert _json(capsys, lenh, folder)[0] == 0
    code, data = _json(capsys, "tu-dong", folder, "--khong-word")
    assert code == 0 and data["thieu_khoa"] and Path(data["path"]).is_file()
    assert [a["muc"] for a in ho_so.doc(folder)["anh"]] == ["bom"]
    assert khong_khoa == []


@pytest.mark.parametrize("argv", [["--ky-tu", "4999"], ["--ky-tu", "200001"]])
def test_tc20_tuy_chon_ngoai_khoang(khong_khoa, tmp_path, capsys, argv):
    folder = du_an_ai(tmp_path / "p")
    assert _json(capsys, "viec", folder, *argv)[0] == 1


def test_tc21_nop_goi_cu_hoac_file_sai(khong_khoa, tmp_path, capsys):
    folder = du_an_ai(tmp_path / "p")
    _c, data = _json(capsys, "viec", folder, "--loai", "trich")
    ma = next(g["ma"] for g in data["goi"] if "thiet-bi" in g["ma"])
    truoc = Path(folder, "ho-so.json").read_bytes()
    kq = tmp_path / "k.json"
    for chu in ("rác", '{"muc": 1}', ""):
        kq.write_text(chu, encoding="utf-8")
        assert _json(capsys, "nop", folder, ma, str(kq))[0] == 1
    assert _json(capsys, "nop", folder, ma, str(tmp_path / "khong-co.json"))[0] == 1
    kq.write_text('{"muc": []}', encoding="utf-8")
    assert _json(capsys, "nop", folder, "trich-thiet-bi-0000000000", str(kq))[0] == 1
    assert _json(capsys, "nop", folder, "../../x", str(kq))[0] == 1
    # sửa file gói trên đĩa không đổi được nội dung kiểm
    Path(folder, "viec", ma + ".json").write_text("{}", encoding="utf-8")
    Path(folder, "nguon", "tai-lieu.txt").write_text("Máy bơm công suất 30 kW", encoding="utf-8")
    nguon.quet(folder)
    assert _json(capsys, "nop", folder, ma, str(kq))[0] == 1
    assert Path(folder, "ho-so.json").read_bytes() == truoc


def _nop_song_song(tmp_path, folder, viec_nop):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLT_KTNL_AI")}
    env.update(HOME=str(tmp_path / "home"), LOCALAPPDATA=str(tmp_path / "home"),
               PYTHONPATH=str(GOC), PYTHONUSERBASE=os.path.expanduser("~/.local"))
    procs = [subprocess.Popen(
        [sys.executable, "-m", "modules.baocao_ktnl", "nop", folder, ma, str(path)],
        cwd=GOC, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8") for ma, path in viec_nop]
    out = [p.communicate(timeout=120) for p in procs]
    assert [p.returncode for p in procs] == [0] * len(procs), out


def test_tc21_hai_tien_trinh_nop_cung_luc(tmp_path):
    folder = du_an_ai(tmp_path / "p")
    nguon.quet(folder)
    nop = []
    for g in viec.goi_viec(folder, "trich"):
        path = tmp_path / f"{g.ma}.json"
        muc = []
        if g.nhom == "thiet-bi":
            muc = [muc_trich("thiet_bi", {"ten": "Máy bơm A"}, "T01#d2",
                             "Máy bơm A công suất 15 kW")]
        if g.nhom == "chung":
            muc = [muc_trich("thong_tin_chung", {"dia_chi": "Số 5 đường Ví dụ"}, "T01#d1",
                             "Địa chỉ: Số 5 đường Ví dụ")]
        path.write_text(json.dumps({"muc": muc}), encoding="utf-8")
        nop.append((g.ma, path))
    _nop_song_song(tmp_path, folder, nop)
    h = ho_so.doc(folder)
    assert h["thiet_bi"] == [{"ten": "Máy bơm A"}]
    assert h["thong_tin_chung"]["dia_chi"] == "Số 5 đường Ví dụ"
    assert viec.goi_viec(folder, "trich") == []


def test_tc21_nop_anh_cung_luc(tmp_path):
    folder = du_an_ai(tmp_path / "p", so_anh=4)
    viec.cau_hinh(folder, anh_lo=1)
    nguon.quet(folder)
    nop = []
    for g in viec.goi_viec(folder, "anh"):
        path = tmp_path / f"{g.ma}.json"
        path.write_text(json.dumps(tra_loi_noi_dung(g.chi_dan, g.du_lieu)), encoding="utf-8")
        nop.append((g.ma, path))
    assert len(nop) == 4
    _nop_song_song(tmp_path, folder, nop)
    assert len(ho_so.doc(folder)["anh"]) == 4


def test_tc23_thu_muc_khac_va_ten_tieng_viet(tmp_path):
    folder = du_an_ai(tmp_path / "Hồ sơ kiểm toán số 1")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLT_KTNL_AI")}
    env.update(HOME=str(tmp_path / "home"), PYTHONPATH=str(GOC),
               PYTHONUSERBASE=os.path.expanduser("~/.local"))
    run = subprocess.run([sys.executable, "-m", "modules.baocao_ktnl", "viec",
                          "Hồ sơ kiểm toán số 1", "--json"], cwd=tmp_path, env=env,
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["goi"] and Path(folder, "viec").is_dir()
