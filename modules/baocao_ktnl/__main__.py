"""Dòng lệnh: ``python -m modules.baocao_ktnl <tao|kiem|xuat|muc|mau|quet|trich|anh|viet|tu-dong|viec|nop|con-lai>``."""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import sys

from modules.baocao_ktnl import ho_so, mau_cau

_GIAI_THICH = {
    "nganh": "nha_may | benh_vien | toa_nha",
    "thong_tin_chung": "ngày dạng YYYY-MM-DD; chưa biết để null",
    "thiet_bi": "[{ten, he_thong, loai, so_luong, p_dinh_muc_kw, p_do_kw, gio_ngay, ngay_nam, "
                "he_so_su_dung, khu_vuc, tinh_can_bang, ...}]; he_thong: " + ", ".join(ho_so.HE_THONG),
    "dinh_muc": "[{ma, ten, quy_mo, san_luong_qd, dien_kwh, nhiet_mj, sec_thuc_te, "
                "dinh_muc_nhap, ghi_chu}]; ma là id trong static/ktnl-template/dinh_muc_sec.json",
    "qlnl": "mức 0..4 cho " + ", ".join(ho_so.KHIA_CANH_QLNL) + "; nhan_xet là chữ",
    "anh": "[{file, muc, chu_thich, thu_tu}]; muc xem lệnh `muc`",
    "van_ban": "{id mục: chữ thay đoạn mặc định}; id xem lệnh `muc`",
    "tep": "đường dẫn tương đối trong thư mục dự án: dlnl, gp (Excel), kew (ZIP đo), "
           "kew_ket_qua (thư mục đã có Chương 4, Chương 5, Bảng 6.3)",
}


_THIEU_KHOA = ("Chưa có khoá API. Nhập khoá trong phần cài đặt AI của ứng dụng hoặc đặt "
               "PLT_KTNL_AI_URL, PLT_KTNL_AI_KEY, PLT_KTNL_AI_MODEL; hoặc để AI agent làm bằng "
               "lệnh viec và nop.")


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="in kết quả dạng JSON")
    p = argparse.ArgumentParser(prog="python -m modules.baocao_ktnl", parents=[common],
                                description="Hồ sơ dự án và báo cáo kiểm toán năng lượng.")
    sub = p.add_subparsers(dest="lenh", required=True)
    for name, text in (("tao", "tạo thư mục dự án"), ("kiem", "kiểm hồ sơ"),
                       ("xuat", "xuất báo cáo Word")):
        s = sub.add_parser(name, help=text, parents=[common])
        s.add_argument("thu_muc")
        if name == "xuat":
            s.add_argument("-o", "--out")
            s.add_argument("--khong-word", action="store_true",
                           help="không cập nhật trường bằng Microsoft Word")
    for name, text in (("quet", "quét nguon/ và anh/"), ("trich", "trích dữ liệu bằng API AI"),
                       ("anh", "xếp ảnh"), ("viet", "viết nội dung bằng API AI"),
                       ("tu-dong", "quét, trích, xếp ảnh, viết rồi xuất"),
                       ("viec", "xuất gói việc cho AI agent"), ("nop", "nộp kết quả một gói"),
                       ("con-lai", "việc còn thiếu và câu hỏi cho KTV")):
        s = sub.add_parser(name, help=text, parents=[common])
        s.add_argument("thu_muc")
        if name in ("trich", "tu-dong", "viec"):
            s.add_argument("--ky-tu", type=int, help="số ký tự mỗi gói trích")
        if name in ("anh", "tu-dong", "viec"):
            s.add_argument("--lo", type=int, help="số ảnh mỗi lô")
            s.add_argument("--canh", type=int, help="cạnh dài ảnh gửi đi (px)")
            s.add_argument("--moi-cho", type=int, help="số ảnh tối đa mỗi chỗ")
        if name in ("trich", "anh", "viet"):
            s.add_argument("--lam-lai", action="store_true", help="làm lại cả gói đã xong")
        if name == "tu-dong":
            s.add_argument("-o", "--out")
            s.add_argument("--khong-word", action="store_true")
        if name == "viec":
            s.add_argument("--loai", choices=("trich", "anh", "viet"))
        if name == "nop":
            s.add_argument("ma")
            s.add_argument("file")
    sub.add_parser("muc", help="id mục văn bản và chỗ đặt hình", parents=[common])
    sub.add_parser("mau", help="in hồ sơ rỗng kèm giải thích", parents=[common])
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    as_json = getattr(args, "json", False)

    def done(code: int, lines: list[str], **data) -> int:
        if as_json:
            print(json.dumps({"ok": code == 0, "lenh": args.lenh, "loi": [], **data},
                             ensure_ascii=False))
        else:
            for line in lines:
                print(line, file=sys.stdout if code in (0, 3) else sys.stderr)
        return code

    try:
        return _chay(args, done, as_json)
    except ho_so.HoSoError as exc:
        return done(1, [str(exc)], loi=str(exc).split("\n"))
    except Exception as exc:                        # noqa: BLE001
        message = f"Lỗi không xử lý được: {type(exc).__name__}: {exc}".replace("\n", " ")
        print(message, file=sys.stderr)
        if as_json:
            done(1, [], loi=[message])
        return 1


def _chay(args, done, as_json) -> int:
    if args.lenh == "muc":
        muc = [{"id": m.id, "tieu_de": m.tieu_de} for m in mau_cau.MUC.values()]
        hinh = [{"id": c.id, "tieu_de": c.tieu_de, "vi_tri": c.vi_tri, "bat_buoc": c.bat_buoc}
                for c in mau_cau.CHO_HINH.values()]
        lines = ["Mục văn bản:"] + [f"  {m['id']}: {m['tieu_de']}" for m in muc]
        lines += ["Chỗ đặt hình:"] + [f"  {c['id']}: {c['tieu_de']} ({c['vi_tri']})"
                                     + (", bắt buộc" if c["bat_buoc"] else "") for c in hinh]
        return done(0, lines, muc=muc, cho_hinh=hinh)
    if args.lenh == "mau":
        data = {"_giai_thich": _GIAI_THICH, **ho_so.rong()}
        print(json.dumps({"ok": True, "lenh": "mau", "loi": [], "ho_so": data} if as_json else data,
                         ensure_ascii=False, indent=None if as_json else 2))
        return 0
    folder = args.thu_muc
    if args.lenh == "tao":
        ho_so.tao(folder)
        path = os.path.abspath(os.path.join(folder, ho_so.TEN_FILE))
        return done(0, [f"Đã tạo {path}"], path=path)
    if not os.path.isfile(os.path.join(folder, ho_so.TEN_FILE)):
        msg = f"Không tìm thấy {ho_so.TEN_FILE} trong thư mục: {folder}"
        return done(2, [msg], loi=[msg])
    if args.lenh == "kiem":
        errors = ho_so.kiem(ho_so.doc(folder), folder)
        if errors:
            return done(1, errors, loi=errors)
        return done(0, ["Hồ sơ hợp lệ."])

    if args.lenh != "xuat":
        return _ai(args, done, folder)

    from modules.baocao_ktnl import can_bang
    from modules.baocao_ktnl.ghep import xuat_bao_cao

    def progress(pct, text):
        print(f"[{pct:3d}%] {text}", file=sys.stderr)

    # pipeline KEW có in ra stdout: chuyển sang stderr để --json chỉ có một đối tượng
    with contextlib.redirect_stdout(sys.stderr):
        result = xuat_bao_cao(folder, args.out, cap_nhat_word=not args.khong_word,
                              tien_trinh=progress)
    lines = [f"Đã xuất: {result.path}", f"Cảnh báo: {len(result.canh_bao)}"]
    lines += [f"  - {c}" for c in result.canh_bao]
    lines.append(f"Còn thiếu: {len(result.thieu)} mục")
    khac, gop = can_bang.gop_thieu(result.thieu)
    lines += [f"  - {t.vi_tri}: {t.nhan} ({t.khoa})" for t in khac]
    lines += [f"  - 4.4: {gop}"] if gop else []
    return done(0, lines, path=result.path, canh_bao=result.canh_bao,
                thieu=[dataclasses.asdict(t) for t in result.thieu], doi_chieu=result.doi_chieu)


def _tien_do(pct, text):
    print(f"[{pct:3d}%] {text}", file=sys.stderr)


def _quet(folder) -> tuple[dict, list[str]]:
    """Quét nguồn rồi gỡ giá trị không còn trong nguồn."""
    from modules.baocao_ktnl import nguon, trich_xuat

    kq = nguon.quet(folder)
    da_go = trich_xuat.don_nguon(folder)
    count: dict = {}
    for t in kq.tep:
        count[t["loai"]] = count.get(t["loai"], 0) + 1
    lines = ["Đã quét: " + (", ".join(f"{k} {v}" for k, v in sorted(count.items())) or "không có tệp")]
    lines += [f"  Điền tep.{k} = {v}" for k, v in kq.tu_dien.items()]
    lines += [f"  Bỏ qua {b['duong_dan']}: {b['ly_do']}" for b in kq.bo_qua]
    lines += [f"  - {c}" for c in kq.canh_bao]
    lines += [f"  - {m['khoa']}: {m['ly_do']}" for m in da_go]
    return {"so_tep": count, "ung_vien": kq.ung_vien, "tu_dien": kq.tu_dien, "bo_qua": kq.bo_qua,
            "canh_bao": kq.canh_bao, "da_go": da_go}, lines


def _cau_hinh(args, folder) -> None:
    from modules.baocao_ktnl import viec

    viec.cau_hinh(folder, ky_tu_goi=getattr(args, "ky_tu", None),
                  anh_lo=getattr(args, "lo", None), anh_canh=getattr(args, "canh", None),
                  anh_moi_cho=getattr(args, "moi_cho", None))


def _api(folder, loai: str, lam_lai: bool = False) -> tuple[dict, list[str]]:
    """Dựng các gói của một loại và gửi cho dịch vụ AI."""
    from modules.baocao_ktnl import viec
    from modules.ktnl import ai_assist

    goi = viec.goi_viec(folder, loai, tat_ca=lam_lai)
    if goi:
        print(f"Gửi {len(goi)} gói '{loai}' tới {ai_assist.host()}", file=sys.stderr)
    kq = viec.chay_api(folder, goi, _tien_do)
    lines = [f"{loai}: xong {len(kq['xong'])}/{len(goi)} gói"]
    lines += [f"  - {e['ma']}: {'; '.join(e['loi'])}" for e in kq["loi"]]
    if kq["dung_som"]:
        lines.append("  Đã dừng sớm do dịch vụ AI lỗi; phần đã xong được giữ.")
    return kq, lines


def _tom_tat_kew(folder) -> tuple[dict, list[str]]:
    from modules.baocao_ktnl import trich_xuat

    kq = trich_xuat.lay_kew(folder)
    lines = [f"Bảng KEW: ghi {len(kq.ghi)} trường"] if kq.ghi else []
    lines += [f"  - {c}" for c in kq.canh_bao]
    return {"ghi": kq.ghi, "can_xem": kq.can_xem, "canh_bao": kq.canh_bao}, lines


def _gop_lap(lines) -> list[str]:
    """Gộp các dòng giống nhau, kèm số lần."""
    count: dict = {}
    for line in lines:
        count[line] = count.get(line, 0) + 1
    return [line if n == 1 else f"{line} (x{n})" for line, n in count.items()]


def _ai(args, done, folder) -> int:
    """Các lệnh đợt 2. Mọi thứ in trong lúc làm đi ra stderr để --json chỉ có một đối tượng."""
    with contextlib.redirect_stdout(sys.stderr):
        code, lines, data = _ai_chay(args, folder)
    return done(code, lines, **data)


def _ai_chay(args, folder) -> tuple[int, list[str], dict]:
    from modules.baocao_ktnl import viec
    from modules.ktnl import ai_assist

    lenh = args.lenh
    if lenh == "quet":
        data, lines = _quet(folder)
        return 0, lines, data
    if lenh == "nop":
        try:
            kq = viec.nop(folder, args.ma, args.file)
        except viec.KetQuaSai as exc:
            return 1, _gop_lap(exc.loi), {"loi": exc.loi}
        lines = [f"Đã ghi: {', '.join(kq.ghi) or 'không có khoá mới'}"]
        lines += _gop_lap(f"  - {m['khoa']}: {m['ly_do']}" for m in kq.can_xem)
        if kq.bo:
            lines.append("Có mục bị bỏ: sửa rồi nộp lại cùng mã gói, chỉ gửi các mục bị bỏ cũng "
                         "được; phần đã nhận được giữ.")
        lines.append(f"Nhận {kq.nhan} mục, bỏ {kq.bo} mục, {kq.bo_truong} trường")
        return (3 if kq.bo else 0), lines, {"ghi": kq.ghi, "can_xem": kq.can_xem,
                                             "nhan": kq.nhan, "bo": kq.bo,
                                             "bo_truong": kq.bo_truong}
    if lenh == "con-lai":
        return _con_lai(folder)

    _cau_hinh(args, folder)
    if lenh == "viet":
        if not ai_assist.enabled():
            return 1, [_THIEU_KHOA], {"loi": [_THIEU_KHOA], "thieu_khoa": True}
        kq, lines = _api(folder, "viet", args.lam_lai)
        loi = [f"{e['ma']}: {'; '.join(e['loi'])}" for e in kq["loi"]]
        return 1 if loi else 0, lines, {"viet": kq, "loi": loi}

    quet, lines = _quet(folder)
    data: dict = {"quet": quet}
    if lenh == "anh":
        if not ai_assist.enabled():
            from modules.baocao_ktnl import anh

            kq = anh.xep_theo_ten(folder)
            lines.append(f"Chưa có khoá API: xếp ảnh theo tên file, đặt {len(kq.ghi)} ảnh.")
            data.update(ghi=kq.ghi, thieu_khoa=True)
            return 0, lines, data
        kq, more = _api(folder, "anh", args.lam_lai)
        data["anh"] = kq
        loi = [f"{e['ma']}: {'; '.join(e['loi'])}" for e in kq["loi"]]
        return 1 if loi else 0, lines + more, {**data, "loi": loi}

    data["kew"], more = _tom_tat_kew(folder)
    lines += more
    if lenh == "viec":
        goi = viec.xuat_goi(folder, args.loai)
        lines.append(f"Còn {len(goi)} gói việc trong {viec.duong(folder, 'viec')}")
        for g in goi:
            lines.append(f"  {g['ma']}: {g['file']}")
            lines += [f"      ảnh cần nhìn: {a}" for a in g["anh"]]
        return 0, lines, {**data, "goi": goi}
    if lenh == "trich":
        if not ai_assist.enabled():
            return 1, lines + [_THIEU_KHOA], {**data, "loi": [_THIEU_KHOA], "thieu_khoa": True}
        kq, more = _api(folder, "trich", args.lam_lai)
        data["trich"] = kq
        loi = [f"{e['ma']}: {'; '.join(e['loi'])}" for e in kq["loi"]]
        return 1 if loi else 0, lines + more, {**data, "loi": loi}

    # tu-dong
    loi: list = []
    if ai_assist.enabled():
        for loai in ("trich", "anh", "viet"):
            kq, more = _api(folder, loai)
            data[loai] = kq
            lines += more
            loi += [f"{e['ma']}: {'; '.join(e['loi'])}" for e in kq["loi"]]
            if kq["dung_som"]:
                break
    else:
        from modules.baocao_ktnl import anh

        kq = anh.xep_theo_ten(folder)
        lines += [_THIEU_KHOA, f"Xếp ảnh theo tên file: đặt {len(kq.ghi)} ảnh."]
        data["thieu_khoa"] = True
    from modules.baocao_ktnl.ghep import xuat_bao_cao

    result = xuat_bao_cao(folder, args.out, cap_nhat_word=not args.khong_word,
                          tien_trinh=_tien_do)
    lines += [f"Đã xuất: {result.path}", f"Cảnh báo: {len(result.canh_bao)}"]
    lines += [f"  - {c}" for c in result.canh_bao]
    lines.append(f"Còn thiếu: {len(result.thieu)} mục (xem lệnh con-lai)")
    data.update(path=result.path, canh_bao=result.canh_bao,
                thieu=[dataclasses.asdict(t) for t in result.thieu], loi=loi)
    return 1 if loi else 0, lines, data


def _con_lai(folder) -> tuple[int, list[str], dict]:
    from modules.baocao_ktnl import can_bang, nguon, viec
    from modules.baocao_ktnl.ghep import lap_nhap

    trang_thai = viec.trang_thai(folder)
    goi = [{"ma": g.ma, "loai": g.loai, "loi": (trang_thai.get(g.ma) or {}).get("loi") or []}
           for g in viec.goi_viec(folder)]
    # hỏi từng loại: khi còn gói trích thì goi_viec(None) không liệt kê gói viết
    hien_hanh = {g.ma for loai in viec.LOAI for g in viec.goi_viec(folder, loai, tat_ca=True)}
    hien_hanh |= {"go-cu", "kew"}
    can_xem = [m for ma, items in viec.can_xem(folder).items() if ma in hien_hanh for m in items]
    ung_vien = {k: v for k, v in (nguon.chi_muc(folder).get("ung_vien") or {}).items()
                if len(v) > 1 and not (viec.ho_so.doc(folder).get("tep") or {}).get(k)}
    cau_hoi, seen = [], set()
    thieu = lap_nhap(folder).thieu
    khac, gop = can_bang.gop_thieu(thieu)
    for t in khac:
        if t.khoa not in seen:
            seen.add(t.khoa)
            cau_hoi.append(f"Cho biết {t.nhan} (mục {t.vi_tri})")
    if gop:
        cau_hoi.append(f"{gop} (mục 4.4)")
    lines = [f"Gói chưa xong: {len(goi)}"]
    lines += [f"  {g['ma']}" + (f": {'; '.join(g['loi'])}" if g["loi"] else "") for g in goi]
    lines.append(f"Cần người xem: {len(can_xem)}")
    lines += [f"  - {m['khoa']}: {m['ly_do']} (giá trị: {m['gia_tri']}; nguồn: {m['nguon']})"
              for m in can_xem]
    lines += [f"Chọn tep.{k}: {', '.join(v)}" for k, v in ung_vien.items()]
    lines.append(f"Câu hỏi cho KTV: {len(cau_hoi)}")
    lines += [f"  - {c}" for c in cau_hoi]
    return 0, lines, {"goi": goi, "can_xem": can_xem, "ung_vien": ung_vien, "cau_hoi": cau_hoi,
                      "thieu": [dataclasses.asdict(t) for t in thieu]}


if __name__ == "__main__":
    sys.exit(main())
