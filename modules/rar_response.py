"""Đổi phản hồi tải về dạng ZIP sang RAR khi trang web yêu cầu (header ``X-PLT-Archive: rar``).

Các endpoint vẫn chỉ sinh ZIP. Người gọi API không gửi header thì nhận ZIP như cũ.
"""

from __future__ import annotations

import os
import shutil
import tempfile

from flask import Flask, Response, current_app, request, send_file
from werkzeug.http import parse_options_header

from modules import archive

REQUEST_HEADER = "X-PLT-Archive"
FALLBACK_HEADER = "X-PLT-Archive-Fallback"
_ZIP_MIMETYPES = ("application/zip", "application/x-zip-compressed")
_DEFAULT_NAME = "ket-qua.rar"


def _wants_rar(response: Response) -> bool:
    return (
        request.headers.get(REQUEST_HEADER, "").strip().lower() == "rar"
        and request.method != "HEAD"
        and response.status_code == 200
        and response.mimetype in _ZIP_MIMETYPES
    )


def _rar_name(response: Response) -> str:
    # Werkzeug giải mã ``filename*`` (UTF-8) và cho đè lên ``filename``.
    _, options = parse_options_header(response.headers.get("Content-Disposition", ""))
    name = options.get("filename")
    return archive.strip_archive_ext(name) + ".rar" if name else _DEFAULT_NAME


def _pack(source):
    """File tạm (tự xóa khi đóng) chứa bản RAR của ZIP đang mở ``source``."""
    work = tempfile.mkdtemp(prefix="plt_rar_")
    try:
        zip_path = os.path.join(work, "in.zip")
        rar_path = os.path.join(work, "out.rar")
        with open(zip_path, "wb") as handle:
            shutil.copyfileobj(source, handle, 1 << 20)
        archive.zip_to_rar(zip_path, rar_path)
        result = tempfile.TemporaryFile()
        try:
            with open(rar_path, "rb") as handle:
                shutil.copyfileobj(handle, result, 1 << 20)
        except BaseException:
            result.close()
            raise
    finally:
        # Dọn lỗi (Windows còn giữ file) không được làm bỏ RAR đã nén xong.
        shutil.rmtree(work, ignore_errors=True)
    return result


def _as_rar(response: Response) -> Response:
    if not _wants_rar(response):
        return response
    source = None
    position = 0
    result = None
    try:
        if not archive.find_rar_exe():
            raise archive.RarUnavailableError("Không có Rar.exe.")
        # FileWrapper của Werkzeug và buffer của Waitress đều giữ file ở ``.file``.
        source = getattr(response.response, "file", None)
        position = source.tell()
        result = _pack(source)
        size = result.seek(0, os.SEEK_END)
        result.seek(0)
        converted = send_file(
            result,
            mimetype="application/vnd.rar",
            as_attachment=True,
            download_name=_rar_name(response),
            conditional=False,
        )
        converted.content_length = size
        for key, value in response.headers.items():
            if key.lower().startswith("x-") or key.lower() == "access-control-expose-headers":
                converted.headers[key] = value
    except Exception as exc:  # noqa: BLE001 - không được làm mất kết quả đã tạo
        if result is not None:
            result.close()
        if source is not None and hasattr(source, "seek"):
            source.seek(position)
        missing = isinstance(exc, archive.RarUnavailableError)
        current_app.logger.warning("Không tạo được RAR (%s), trả ZIP.", type(exc).__name__)
        response.headers[FALLBACK_HEADER] = "missing" if missing else "error"
        return response
    response.close()  # nhả file nguồn
    return converted


def init_app(app: Flask) -> None:
    app.after_request(_as_rar)
