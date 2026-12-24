"""API của màn hình "Báo cáo KTNL". Trình duyệt chỉ gửi mã dự án và đường dẫn tương đối."""
from __future__ import annotations

import io
import json
import logging

from flask import Blueprint, current_app, jsonify, request, send_file
from werkzeug.exceptions import ClientDisconnected, HTTPException, RequestEntityTooLarge

from modules.baocao_ktnl import bieu_mau, chay_nen, dinh_muc, ho_so, kho, sua, viec

baocao_ktnl_bp = Blueprint("baocao_ktnl", __name__)
MAX_JSON = 8 * 1024 * 1024
_log = logging.getLogger(__name__)
_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _loi(ma_loi: str, thong_bao: str, http: int, **them):
    return jsonify({"error": thong_bao, "code": ma_loi, **them}), http


@baocao_ktnl_bp.errorhandler(RequestEntityTooLarge)
def _qua_lon(_exc):
    gioi_han = current_app.config.get("MAX_CONTENT_LENGTH")
    them = f" {gioi_han // (1024 * 1024)} MB" if gioi_han else ""
    return _loi("qua_lon", f"File hoặc dữ liệu vượt quá giới hạn{them} của máy chủ.", 413)


@baocao_ktnl_bp.errorhandler(Exception)
def _xu_ly_loi(exc):
    if isinstance(exc, HTTPException):
        return exc
    ma = (request.view_args or {}).get("ma")
    folder = None
    if ma:
        try:
            folder = kho.thu_muc(ma)
        except kho.LoiApi:
            pass
    if isinstance(exc, kho.LoiApi):
        return _loi(exc.ma_loi, exc.thong_bao, exc.http, **exc.them)
    if isinstance(exc, ho_so.HoSoError):
        text = kho.sach_loi(exc, folder)
        if "tiến trình khác ghi" in text:
            return _loi("ban", text, 409)
        return _loi("khong_hop_le", text, 400)
    if isinstance(exc, PermissionError):
        return _loi("ban", "File đang được chương trình khác mở. Hãy đóng file rồi thử lại.", 409)
    _log.error("Lỗi ở %s", request.endpoint, exc_info=exc)
    return _loi("loi", "Có lỗi không lường trước, xem cửa sổ server.", 500)


@baocao_ktnl_bp.after_request
def _khong_luu(response):
    if response.mimetype == "application/json":
        response.headers["Cache-Control"] = "no-store"
    return response


@baocao_ktnl_bp.before_request
def _chi_nhan_json():
    if request.method != "POST":
        return None
    if request.mimetype != "application/json":
        return _loi("sai_kieu_noi_dung", "Yêu cầu phải là JSON.", 415)
    if (request.content_length or 0) > MAX_JSON:
        return _loi("qua_lon", "Dữ liệu gửi lên quá lớn.", 413)
    return None


def _than() -> dict:
    raw = request.stream.read(MAX_JSON + 1)
    while len(raw) <= MAX_JSON:
        more = request.stream.read(MAX_JSON + 1 - len(raw))
        if not more:
            break
        raw += more
    if len(raw) > MAX_JSON:
        raise kho.LoiApi("qua_lon", "Dữ liệu gửi lên quá lớn.", 413)

    def tu_choi(value):
        raise ValueError(value)

    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=tu_choi)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise kho.sai("JSON không hợp lệ.") from exc
    if not isinstance(data, dict):
        raise kho.sai("Dữ liệu gửi lên phải là một đối tượng JSON.")
    return data


# ── danh mục, dự án ──

@baocao_ktnl_bp.route("/danh-muc")
def danh_muc():
    return jsonify(bieu_mau.danh_muc())


@baocao_ktnl_bp.route("/ai")
def ai():
    from modules.ktnl import ai_assist

    return jsonify({"co_khoa": ai_assist.enabled(), "may_chu": ai_assist.host() or ""})


@baocao_ktnl_bp.route("/du-an", methods=["GET"])
def liet_ke():
    return jsonify({"du_an": kho.liet_ke()})


@baocao_ktnl_bp.route("/du-an", methods=["POST"])
def tao():
    data = _than()
    return jsonify(kho.tao_du_an(data.get("ten"), data.get("nganh"))), 201


@baocao_ktnl_bp.route("/du-an/<ma>")
def mo(ma):
    folder = kho.thu_muc(ma)
    info = kho.doc_du_an(folder)
    h = ho_so.doc(folder)
    return jsonify({"ma": ma, "ten": info.get("ten") or ma, "nganh": h.get("nganh"),
                    "tao_luc": info.get("tao_luc"), "phien_ban": kho.phien_ban(folder),
                    "viec": chay_nen.lay(folder), "ket_qua": sua.ket_qua(folder)})


@baocao_ktnl_bp.route("/du-an/<ma>/ten", methods=["POST"])
def doi_ten(ma):
    folder = kho.thu_muc(ma)
    return jsonify({"ten": kho.doi_ten(folder, _than().get("ten"))})


@baocao_ktnl_bp.route("/du-an/<ma>/xoa", methods=["POST"])
def xoa(ma):
    folder = kho.thu_muc(ma)
    if _than().get("xac_nhan") is not True:
        raise kho.sai("Cần xác nhận xoá dự án.")
    with chay_nen.KHOA:
        chay_nen.cam_khi_chay(folder)
        kho.xoa_du_an(folder)
        chay_nen.quen(folder)
    return jsonify({"ok": True})


# ── file ──

@baocao_ktnl_bp.route("/du-an/<ma>/tep", methods=["PUT"])
def tai_len(ma):
    folder = kho.thu_muc(ma)
    if request.mimetype != "application/octet-stream":
        raise kho.LoiApi("sai_kieu_noi_dung", "File tải lên phải ở dạng nhị phân.", 415)
    do_dai = request.content_length
    if do_dai is None:
        raise kho.LoiApi("thieu_do_dai", "Thiếu độ dài file.", 411)
    chay_nen.cam_khi_chay(folder, "quet", "doc")
    try:
        out = kho.tai_len(folder, request.args.get("duong"), request.stream, do_dai,
                          request.args.get("thu_muc") == "1")
    except ClientDisconnected as exc:
        raise kho.sai("Tải lên bị đứt giữa chừng, hãy thử lại.") from exc
    return jsonify(out), 201


@baocao_ktnl_bp.route("/du-an/<ma>/tep", methods=["GET"])
def danh_sach(ma):
    return jsonify(kho.danh_sach_tep(kho.thu_muc(ma)))


@baocao_ktnl_bp.route("/du-an/<ma>/tep/vai-tro", methods=["POST"])
def vai_tro(ma):
    folder = kho.thu_muc(ma)
    data = _than()
    duong = kho.dat_vai_tro(folder, data.get("khoa"), data.get("duong_dan"), data.get("cu"))
    return jsonify({"khoa": data.get("khoa"), "duong_dan": duong,
                    "phien_ban": kho.phien_ban(folder)})


@baocao_ktnl_bp.route("/du-an/<ma>/tep/xoa", methods=["POST"])
def xoa_tep(ma):
    folder = kho.thu_muc(ma)
    data = _than()
    chay_nen.cam_khi_chay(folder)
    kho.xoa_tep(folder, data.get("duong_dan"))
    return jsonify({"ok": True, "phien_ban": kho.phien_ban(folder)})


@baocao_ktnl_bp.route("/du-an/<ma>/anh")
def anh(ma):
    folder = kho.thu_muc(ma)
    data = kho.anh_jpeg(folder, request.args.get("file"),
                        request.args.get("co", 320, type=int),
                        request.args.get("xoay", 0, type=int))
    response = send_file(io.BytesIO(data), mimetype="image/jpeg")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ── việc nền ──

@baocao_ktnl_bp.route("/du-an/<ma>/viec", methods=["POST"])
def bat_dau(ma):
    folder = kho.thu_muc(ma)
    data = _than()
    return jsonify(chay_nen.bat_dau(folder, data.get("loai"), data.get("ai") is True,
                                    data.get("may_chu"), data.get("muc"))), 202


@baocao_ktnl_bp.route("/du-an/<ma>/viec", methods=["GET"])
def xem_viec(ma):
    return jsonify({"viec": chay_nen.lay(kho.thu_muc(ma))})


@baocao_ktnl_bp.route("/du-an/<ma>/viec/dung", methods=["POST"])
def dung(ma):
    folder = kho.thu_muc(ma)
    _than()
    return jsonify(chay_nen.dung(folder))


# ── hồ sơ ──

@baocao_ktnl_bp.route("/du-an/<ma>/ho-so")
def xem_ho_so(ma):
    return jsonify(sua.xem_ho_so(kho.thu_muc(ma), request.args.get("phien_ban")))


@baocao_ktnl_bp.route("/du-an/<ma>/ho-so/sua", methods=["POST"])
def sua_ho_so(ma):
    folder = kho.thu_muc(ma)
    return jsonify(sua.sua_ho_so(folder, _than().get("sua")))


@baocao_ktnl_bp.route("/du-an/<ma>/dinh-muc")
def xem_dinh_muc(ma):
    return jsonify(dinh_muc.xem(kho.thu_muc(ma)))


@baocao_ktnl_bp.route("/du-an/<ma>/can-xem", methods=["GET"])
def xem_can_xem(ma):
    return jsonify(sua.xem_can_xem(kho.thu_muc(ma)))


@baocao_ktnl_bp.route("/du-an/<ma>/can-xem", methods=["POST"])
def quyet_can_xem(ma):
    folder = kho.thu_muc(ma)
    data = _than()
    return jsonify(sua.quyet(folder, data.get("id"), data.get("nhan")))


@baocao_ktnl_bp.route("/du-an/<ma>/lay-tu", methods=["POST"])
def lay_tu(ma):
    folder = kho.thu_muc(ma)
    tu = _than().get("tu")
    if not isinstance(tu, str):
        raise kho.sai("Hãy chọn dự án cần lấy.")
    return jsonify(sua.lay_tu(folder, kho.thu_muc(tu)))


# ── giải pháp ──

@baocao_ktnl_bp.route("/du-an/<ma>/giai-phap")
def xem_giai_phap(ma):
    return jsonify(sua.xem_giai_phap(kho.thu_muc(ma)))


@baocao_ktnl_bp.route("/du-an/<ma>/giai-phap/thu-vien")
def thu_vien(ma):
    kho.thu_muc(ma)
    return jsonify(sua.thu_vien(request.args.get("q", "")))


@baocao_ktnl_bp.route("/du-an/<ma>/giai-phap/sua", methods=["POST"])
def sua_giai_phap(ma):
    folder = kho.thu_muc(ma)
    return jsonify(sua.sua_giai_phap(folder, _than().get("sua")))


@baocao_ktnl_bp.route("/du-an/<ma>/giai-phap/tinh", methods=["POST"])
def tinh(ma):
    folder = kho.thu_muc(ma)
    _than()
    return jsonify(sua.tinh(folder))


@baocao_ktnl_bp.route("/du-an/<ma>/giai-phap/ghi", methods=["POST"])
def ghi_giai_phap(ma):
    folder = kho.thu_muc(ma)
    data = _than()
    chay_nen.cam_khi_chay(folder, "quet", "doc", "xuat")
    return jsonify(sua.ghi_giai_phap(folder, data.get("dung") is True))


# ── nội dung, kết quả, tải về ──

@baocao_ktnl_bp.route("/du-an/<ma>/noi-dung")
def noi_dung(ma):
    return jsonify(sua.noi_dung(kho.thu_muc(ma)))


@baocao_ktnl_bp.route("/du-an/<ma>/ket-qua")
def ket_qua(ma):
    return jsonify({"ket_qua": sua.ket_qua(kho.thu_muc(ma))})


@baocao_ktnl_bp.route("/du-an/<ma>/tai/word")
def tai_word(ma):
    folder = kho.thu_muc(ma)
    try:
        with open(viec.duong(folder, "ra", "bao-cao-ktnl.docx"), "rb") as f:
            data = f.read()         # đọc hết để Windows không giữ khoá file
    except FileNotFoundError as exc:
        raise kho.khong_co("Chưa tạo báo cáo.") from exc
    ten = kho.doc_du_an(folder).get("ten") or ma
    return send_file(io.BytesIO(data), mimetype=_DOCX, as_attachment=True,
                     download_name=kho.ten_tai_ve(ten, ".docx"))


@baocao_ktnl_bp.route("/du-an/<ma>/tai/goi")
def tai_goi(ma):
    folder = kho.thu_muc(ma)
    chay_nen.cam_khi_chay(folder)
    ten = kho.doc_du_an(folder).get("ten") or ma
    return send_file(kho.dong_goi(folder), mimetype="application/zip", as_attachment=True,
                     download_name=kho.ten_tai_ve(ten, ".zip"))
