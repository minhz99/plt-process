"""Dòng lệnh: ``python -m modules.baocao_ktnl <tao|kiem|xuat|muc|mau>``."""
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
    "qlnl": "mức 0..4 cho " + ", ".join(ho_so.KHIA_CANH_QLNL) + "; nhan_xet là chữ",
    "anh": "[{file, muc, chu_thich, thu_tu}]; muc xem lệnh `muc`",
    "van_ban": "{id mục: chữ thay đoạn mặc định}; id xem lệnh `muc`",
    "tep": "đường dẫn tương đối trong thư mục dự án: dlnl, gp (Excel), kew (ZIP đo), "
           "kew_ket_qua (thư mục đã có Chương 4, Chương 5, Bảng 6.3)",
}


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
                print(line, file=sys.stdout if code == 0 else sys.stderr)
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
    lines += [f"  - {t.vi_tri}: {t.nhan} ({t.khoa})" for t in result.thieu]
    return done(0, lines, path=result.path, canh_bao=result.canh_bao,
                thieu=[dataclasses.asdict(t) for t in result.thieu], doi_chieu=result.doi_chieu)


if __name__ == "__main__":
    sys.exit(main())
