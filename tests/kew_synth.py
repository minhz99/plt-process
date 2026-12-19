"""Bộ sinh dữ liệu hiện trường KEW tổng hợp (không có dữ liệu khách, không file nhị phân).

Tên file không bắt đầu bằng ``test_`` nên pytest không thu thập.
Mọi thứ sinh trong bộ nhớ; ảnh BMP lấy từ ``tests/data/kew``.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

KEW_DIR = Path(__file__).parent / "data" / "kew"
SD_BMPS: tuple[Path, ...] = tuple(KEW_DIR / f"SD{140 + i}.bmp" for i in range(6))
N_ROWS = 60  # chia hết cho 3


@dataclass(frozen=True)
class Channel:
    name: str      # "AVG_VL1[V]" ...
    base: float    # trung bình
    delta: float   # cột avg dòng k: base + delta*((k % 3) - 1)
    margin: float  # _min = avg - margin, _max = avg + margin


def _channels(*, v, i, p_w, pf, q_var, s_va, thdv, tdda, unb_v, unb_a) -> list[Channel]:
    out: list[Channel] = []
    for n in (1, 2, 3):
        out.append(Channel(f"AVG_VL{n}[V]", v, 2.0, 1.0))
    for n in (1, 2, 3):
        out.append(Channel(f"AVG_A{n}[A]", i, i * 0.01, i * 0.005))
    out.append(Channel("AVG_UV[%]", unb_v, 0.1, 0.05))
    out.append(Channel("AVG_UA[%]", unb_a, 0.5, 0.25))
    out.append(Channel("AVG_PF[_]", pf, 0.01, 0.005))
    out.append(Channel("AVG_P[W]", p_w, p_w * 10_000.0 / 450_000.0, p_w * 5_000.0 / 450_000.0))
    out.append(Channel("AVG_Q[var]", q_var, q_var * 5_000.0 / 130_000.0, q_var * 2_500.0 / 130_000.0))
    out.append(Channel("AVG_S[VA]", s_va, s_va * 10_000.0 / 470_000.0, s_va * 5_000.0 / 470_000.0))
    for n in (1, 2, 3):
        out.append(Channel(f"AVG_THDVR{n}[%]", thdv, 0.2, 0.1))
    for n in (1, 2, 3):
        out.append(Channel(f"AVG_THDAR{n}[%]", tdda, 0.5, 0.25))
    return out


def mba_channels(*, v=400.0, i=800.0, p_w=450_000.0, pf=0.96, q_var=130_000.0,
                 s_va=470_000.0, thdv=2.5, tdda=6.0, unb_v=0.5, unb_a=4.0) -> list[Channel]:
    return _channels(v=v, i=i, p_w=p_w, pf=pf, q_var=q_var, s_va=s_va,
                     thdv=thdv, tdda=tdda, unb_v=unb_v, unb_a=unb_a)


def device_channels(*, p_w=45_000.0, i=70.0, pf=0.95) -> list[Channel]:
    s_va = p_w / pf
    q_var = (s_va ** 2 - p_w ** 2) ** 0.5
    return _channels(v=400.0, i=i, p_w=p_w, pf=pf, q_var=q_var, s_va=s_va,
                     thdv=2.5, tdda=6.0, unb_v=0.5, unb_a=4.0)


def expected_stats(ch: Channel) -> dict[str, float]:
    return {
        "avg": ch.base,
        "min": ch.base - ch.delta - ch.margin,
        "max": ch.base + ch.delta + ch.margin,
    }


_REVERSED_NAMES = ("AVG_P[W]", "AVG_Q[var]", "AVG_PF[_]")


def inps_kew_bytes(channels, *, rows: int = N_ROWS, start: datetime = datetime(2024, 5, 1, 8, 0, 0),
                   step_s: int = 60, ct_reversed: bool = False) -> bytes:
    header = ["DATE", "TIME", "ELAPSED TIME"]
    for ch in channels:
        header += [ch.name, "", ""]
    lines = ["KEW6315 INPS SYNTH", ",".join(header)]
    for k in range(rows):
        t = start + timedelta(seconds=step_s * k)
        el = timedelta(seconds=step_s * k)
        h, rem = divmod(int(el.total_seconds()), 3600)
        m, s = divmod(rem, 60)
        cells = [t.strftime("%Y/%m/%d"), t.strftime("%H:%M:%S"), f"{h:02d}:{m:02d}:{s:02d}"]
        for ch in channels:
            avg = ch.base + ch.delta * ((k % 3) - 1)
            lo, hi = avg - ch.margin, avg + ch.margin
            if ct_reversed and ch.name in _REVERSED_NAMES:
                avg, lo, hi = -avg, -hi, -lo
            cells += [f"{avg:.4f}", f"{lo:.4f}", f"{hi:.4f}"]
        lines.append(",".join(cells))
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def overview_png_bytes(color=(30, 120, 200), size=(160, 90)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


@dataclass(frozen=True)
class SynthDevice:
    name: str
    s_code: str
    img_start: int
    type: str
    pdm: float
    stt: int
    ocr: dict
    current_char: str
    channels: list = field(default_factory=list)
    with_png: bool = False
    ct_reversed: bool = False


# THỨ TỰ DÒNG TRONG EXCEL (cố ý khác thứ tự stt, MBA nằm cuối)
DEVICES: tuple[SynthDevice, ...] = (
    SynthDevice("Máy nén khí K2", "S0003", 112, "4", 55, stt=3,
                ocr=dict(p=38.4, cos_phi=0.88, i_max=72, u_min=396, u_max=404,
                         delta_u=0.9, delta_i=5.1, thd=2.2, tdd=10.4),
                current_char="load/unload", channels=device_channels(p_w=38_000.0),
                with_png=False, ct_reversed=False),
    SynthDevice("Biến tần bơm nước B1", "S0002", 106, "vfd", 75, stt=1,
                ocr=dict(p=45.2, cos_phi=0.95, i_max=80, u_min=395, u_max=405,
                         delta_u=0.8, delta_i=3.2, thd=2.1, tdd=8.5),
                current_char="ổn định", channels=device_channels(),
                with_png=True, ct_reversed=True),
    SynthDevice("MBA T1", "S0001", 100, "MBA", 1600, stt=2,
                ocr=dict(p=450, cos_phi=0.96, i_max=830, u_min=397, u_max=403,
                         delta_u=0.6, delta_i=4.5, thd=2.7, tdd=6.5),
                current_char="ổn định", channels=mba_channels(),
                with_png=True, ct_reversed=False),
)
EXCEL_NAME = "hien_truong.xlsx"
REQUIRED_HDR = ("stt", "name", "file", "img", "imgend", "type", "pdm", "current_char")
OCR_HDR = ("p", "cos_phi", "i_max", "u_min", "u_max", "delta_u", "delta_i", "thd", "tdd")


def excel_bytes(devices=DEVICES, *, with_stt: bool = True, with_ocr: bool = True,
                drop: tuple[str, ...] = (), with_current_char: bool = True) -> bytes:
    import openpyxl

    hdr = list(REQUIRED_HDR) + (list(OCR_HDR) if with_ocr else [])
    if not with_stt:
        hdr.remove("stt")
    hdr = [h for h in hdr if h not in drop]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(hdr)
    for d in devices:
        vals = {
            "stt": d.stt, "name": d.name, "file": d.s_code, "img": d.img_start,
            "imgend": d.img_start + 5, "type": d.type, "pdm": d.pdm,
            "current_char": d.current_char if with_current_char else None,
        }
        for k in OCR_HDR:
            vals[k] = d.ocr[k]
        ws.append([vals[h] for h in hdr])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _kew_for(d: SynthDevice, ct_reversed: bool | None = None) -> bytes:
    rev = d.ct_reversed if ct_reversed is None else ct_reversed
    return inps_kew_bytes(d.channels, ct_reversed=rev)


def organized_zip_bytes(*, with_stt: bool = True, root: str = "KEW_Synth",
                        corrupt_kew: str | None = None,
                        drop: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    png = overview_png_bytes()
    bmps = [p.read_bytes() for p in SD_BMPS]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{root}/{EXCEL_NAME}",
                   excel_bytes(with_stt=with_stt, with_ocr=True, drop=drop))
        for d in DEVICES:
            base = f"{root}/{d.name}"
            data = b"\x00\xff\x00garbage" if corrupt_kew == d.name else _kew_for(d)
            z.writestr(f"{base}/INPS{d.s_code[1:]}.KEW", data)
            if d.with_png:
                z.writestr(f"{base}/a.png", png)
            for i in range(6):
                z.writestr(f"{base}/PS-SD{d.img_start + i:03d}.BMP", bmps[i])
    return buf.getvalue()


def field_zip_bytes(*, with_stt: bool = True) -> bytes:
    buf = io.BytesIO()
    png = overview_png_bytes()
    bmps = [p.read_bytes() for p in SD_BMPS]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(EXCEL_NAME, excel_bytes(with_stt=with_stt, with_ocr=False,
                                           with_current_char=False))
        for d in DEVICES:
            z.writestr(f"{d.s_code}/INPS{d.s_code[1:]}.KEW", _kew_for(d, ct_reversed=False))
            if d.with_png:
                z.writestr(f"{d.s_code}/a.png", png)
        for n in range(100, 118):
            z.writestr(f"PS-SD{n:03d}.BMP", bmps[(n - 100) % 6])
    return buf.getvalue()
