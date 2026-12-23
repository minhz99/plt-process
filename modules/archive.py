"""Nhận biết file RAR và đổi sang ZIP để mọi công cụ xử lý chung một đường."""

from __future__ import annotations

import io
import os
import re
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import BinaryIO, Callable

ARCHIVE_EXTS = (".zip", ".rar")
MAX_TOTAL_BYTES = 4 * 1024**3
MAX_ENTRIES = 50_000

_RAR_MAGIC = b"Rar!\x1a\x07"
_RAR5_SIGNATURE = _RAR_MAGIC + b"\x01\x00"
_RAR4_SIGNATURE = _RAR_MAGIC + b"\x00"
# Thư viện UnRAR giữ trạng thái lỗi toàn cục nên mỗi lúc chỉ đọc một file.
_LOCK = threading.Lock()

_EMPTY_ZIP = b"PK\x05\x06" + bytes(18)
_FLAG_SPLIT = 0x03          # mục nối từ phần trước hoặc sang phần sau
_FLAG_ENCRYPTED = 0x04
_FLAG_DIRECTORY = 0x20
_HOST_UNIX = 3
_ERR_END = 10
_ERR_OPEN = 15              # không mở được phần kế tiếp
_REDIR_LINKS = (1, 2, 3, 4)  # symlink Unix, symlink Windows, junction, hardlink
_REDIR_COPY = 5
_REDIR_NAME_CHARS = 4096

_MSG_PASSWORD = "File RAR có mật khẩu, hãy nén lại không đặt mật khẩu."
_MSG_VOLUME = "File RAR chia nhiều phần chưa được hỗ trợ, hãy nén lại thành một file."
_MSG_BROKEN = "File RAR không hợp lệ hoặc bị hỏng."
_MSG_TOO_BIG = "File RAR giải nén ra quá lớn, hãy chia nhỏ rồi nạp lại."


class ArchiveError(ValueError):
    """``str(e)`` là câu tiếng Việt hiển thị được cho người dùng."""


def has_archive_ext(filename: object) -> bool:
    return str(filename or "").lower().endswith(ARCHIVE_EXTS)


def strip_archive_ext(filename: object) -> str:
    """Bỏ MỘT đuôi .zip/.rar."""
    name = str(filename or "")
    return name[:-4] if has_archive_ext(name) else name


def is_rar(source: str | Path | bytes | BinaryIO) -> bool:
    """Nhận theo chữ ký (RAR4 và RAR5), không theo đuôi file."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source[:7]).startswith(_RAR_MAGIC)
    if isinstance(source, (str, Path)):
        try:
            with open(source, "rb") as handle:
                return handle.read(7).startswith(_RAR_MAGIC)
        except OSError:
            return False
    position = source.tell()
    try:
        source.seek(0)
        return source.read(7).startswith(_RAR_MAGIC)
    finally:
        source.seek(position)


def _load_unrar():
    try:
        from unrar.cffi import unrarlib
    except (ImportError, OSError) as exc:
        if sys.version_info >= (3, 10):
            message = (
                "Máy chủ chưa đọc được file RAR. Chạy lại START.cmd để cài thêm, "
                "hoặc nén lại thành ZIP."
            )
        else:
            message = (
                "Máy chủ chưa đọc được file RAR (cần Python 3.10 trở lên). "
                "Hãy nén lại thành ZIP."
            )
        raise ArchiveError(message) from exc
    return unrarlib


def _safe_name(raw: str) -> str:
    """Tên mục an toàn trong ZIP; chuỗi rỗng nghĩa là bỏ mục."""
    text = raw.encode("utf-8", errors="replace").decode("utf-8")
    parts = [p for p in text.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    if parts and re.match(r"^[A-Za-z]:", parts[0]):
        parts[0] = parts[0][2:]
    parts = [re.sub(r"[:\x00-\x1f\x7f]", "_", p) for p in parts]
    return "/".join(p for p in parts if p not in ("", ".", ".."))


class _Sink:
    """Nhận dữ liệu từ callback của UnRAR.

    Callback không được ném lỗi (cffi nuốt mất) nên lỗi được giữ lại để kiểm
    sau khi ``test()`` trở về.
    """

    def __init__(self, target, limit: int) -> None:
        self.target = target
        self.limit = limit
        self.written = 0
        self.error: BaseException | None = None
        self.overflow = False

    def __call__(self, chunk) -> None:
        if self.error is not None or self.overflow:
            return
        try:
            data = bytes(chunk)
            if self.written + len(data) > self.limit:
                self.overflow = True
                return
            self.target.write(data)
            self.written += len(data)
        except BaseException as exc:  # noqa: BLE001 - kiểm lại ở ngoài
            self.error = exc


def _extract_entries(unrarlib, archive, zf, accept, max_total, max_entries):
    """Ghi các mục của archive vào ``zf``; trả danh sách bản sao tham chiếu."""
    ffi = unrarlib.ffi
    total = 0
    count = 0
    copies: list[tuple[str, str]] = []  # (tên mục, tên mục nguồn)

    while True:
        info = ffi.new("struct RARHeaderDataEx *")
        # Thư viện không cấp bộ đệm này; thiếu nó thì không biết mục nguồn của bản sao.
        redir_buffer = ffi.new("wchar_t[]", _REDIR_NAME_CHARS)
        info.RedirName = redir_buffer
        info.RedirNameSize = _REDIR_NAME_CHARS
        code = unrarlib.RARReadHeaderEx(archive.handle, info)
        if code == _ERR_END:
            if not count:  # chữ ký đúng nhưng không đọc được mục nào: cắt cụt hoặc rác
                raise ArchiveError(_MSG_BROKEN)
            return copies
        if code == _ERR_OPEN:
            raise ArchiveError(_MSG_VOLUME)
        if code in (unrarlib.FLAGS_MISSING_PASSWORD, unrarlib.FLAGS_BAD_PASSWORD):
            raise ArchiveError(_MSG_PASSWORD)
        if code != 0:
            raise ArchiveError(_MSG_BROKEN)

        header = unrarlib.RarHeader(archive, info)
        # Phải kiểm trước khi giải nén: callback của thư viện luôn trả 1, khi
        # UnRAR hỏi phần kế tiếp có thể lặp vô hạn.
        if info.Flags & _FLAG_SPLIT:
            raise ArchiveError(_MSG_VOLUME)

        count += 1
        if count > max_entries:
            raise ArchiveError(_MSG_TOO_BIG)

        redir = info.RedirType
        name = _safe_name(ffi.string(info.FileNameW))
        unix_link = info.HostOS == _HOST_UNIX and (info.FileAttr & 0o170000) == 0o120000
        if info.Flags & _FLAG_DIRECTORY or redir in _REDIR_LINKS or unix_link or not name:
            header.skip()
            continue
        if accept is not None and not accept(name):
            header.skip()
            continue
        if info.Flags & _FLAG_ENCRYPTED:
            raise ArchiveError(_MSG_PASSWORD)
        if redir == _REDIR_COPY:
            copies.append((name, _safe_name(ffi.string(redir_buffer))))
            header.skip()
            continue

        size = (info.UnpSizeHigh << 32) | info.UnpSize
        if total + size > max_total:
            raise ArchiveError(_MSG_TOO_BIG)
        with zf.open(zipfile.ZipInfo(name), "w", force_zip64=True) as target:
            sink = _Sink(target, max_total - total)
            header.test(sink)
        if sink.error is not None:
            raise ArchiveError(_MSG_BROKEN) from sink.error
        if sink.overflow:
            raise ArchiveError(_MSG_TOO_BIG)
        total += sink.written


def _read_vint(data: bytes, pos: int) -> tuple[int, int]:
    """Số nguyên độ dài biến thiên của RAR5; trả (giá trị, vị trí kế tiếp)."""
    value = 0
    for shift in range(0, 70, 7):
        byte = data[pos]  # hết dữ liệu thì IndexError
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
    raise IndexError("vint quá dài")


def _rar5_has_end(handle: BinaryIO, size: int) -> bool:
    pos = len(_RAR5_SIGNATURE)
    while pos < size:
        handle.seek(pos)
        start = handle.read(14)  # CRC32 + vint cỡ tiêu đề
        head_size, offset = _read_vint(start, 4)
        handle.seek(pos + offset)
        # Loại, cờ, cỡ vùng phụ, cỡ dữ liệu: nhiều nhất 4 vint ở đầu tiêu đề.
        head = handle.read(min(head_size, 40))
        kind, at = _read_vint(head, 0)
        flags, at = _read_vint(head, at)
        if flags & 0x01:
            _, at = _read_vint(head, at)
        data_size = _read_vint(head, at)[0] if flags & 0x02 else 0
        next_pos = pos + offset + head_size + data_size
        if next_pos > size:
            return False
        # 5: khối kết thúc; 4: tiêu đề mã hóa, không duyệt tiếp được.
        if kind in (4, 5):
            return True
        pos = next_pos
    return False


def _rar4_has_end(handle: BinaryIO, size: int) -> bool:
    pos = len(_RAR4_SIGNATURE)
    old_format = True  # RAR 2.x có thể không ghi khối kết thúc
    while pos + 7 <= size:
        handle.seek(pos)
        head = handle.read(40)
        kind = head[2]
        flags = int.from_bytes(head[3:5], "little")
        head_size = int.from_bytes(head[5:7], "little")
        if kind == 0x7B or (kind == 0x73 and flags & 0x0080):  # kết thúc / mã hóa
            return True
        data_size = int.from_bytes(head[7:11], "little") if flags & 0x8000 else 0
        if kind == 0x74:
            if flags & 0x0100:  # mục lớn hơn 4 GB
                data_size += int.from_bytes(head[32:36], "little") << 32
            # unp_ver 20 cũng gặp ở mục lưu thẳng của RAR 3/4 nên xét thêm
            # năm của file (RAR 3 ra đời năm 2002).
            year = 1980 + (int.from_bytes(head[20:24], "little") >> 25)
            if head[24] >= 29 or year > 2002:
                old_format = False
        if head_size < 7 or pos + head_size + data_size > size:
            return False
        pos += head_size + data_size
    return old_format and pos == size


def _check_end_block(rar_path: str | Path) -> None:
    """UnRAR coi file bị cắt đúng ranh giới mục là "hết file" nên phải tự duyệt khối."""
    size = os.path.getsize(rar_path)
    with open(rar_path, "rb") as handle:
        signature = handle.read(len(_RAR5_SIGNATURE))
        try:
            if signature == _RAR5_SIGNATURE:
                complete = _rar5_has_end(handle, size)
            elif signature.startswith(_RAR4_SIGNATURE):
                complete = _rar4_has_end(handle, size)
            else:  # không nằm ở đầu file: để thư viện quyết định
                return
        except IndexError:
            complete = False
    if not complete:
        raise ArchiveError(_MSG_BROKEN)


def _read_into_zip(unrarlib, rar_path, zip_path, accept, max_total, max_entries):
    """Một lượt đọc RAR ra ZIP mới; trả danh sách bản sao tham chiếu."""
    # Không dùng ``with RarArchive``: assert trong __exit__ có thể che lỗi gốc.
    archive = unrarlib.RarArchive.open_for_processing(str(rar_path))
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
            return _extract_entries(unrarlib, archive, zf, accept, max_total, max_entries)
    finally:
        unrarlib.RARCloseArchive(archive.handle)


def rar_to_zip(
    rar_path: str | Path,
    zip_path: str | Path,
    *,
    accept: Callable[[str], bool] | None = None,
    max_total_bytes: int | None = None,
    max_entries: int | None = None,
) -> None:
    """Đổi một file RAR thành ZIP (không nén). Lỗi thì không để lại ZIP dở dang."""
    max_total = MAX_TOTAL_BYTES if max_total_bytes is None else max_total_bytes
    limit_entries = MAX_ENTRIES if max_entries is None else max_entries
    unrarlib = _load_unrar()

    try:
        with _LOCK:
            copies = _read_into_zip(
                unrarlib, rar_path, zip_path, accept, max_total, limit_entries
            )
            _check_end_block(rar_path)
            if copies:
                with zipfile.ZipFile(zip_path) as zf:
                    missing = {source for _, source in copies} - set(zf.namelist())
                with tempfile.TemporaryDirectory() as workdir:
                    extra = None
                    if missing:  # nguồn bị ``accept`` loại: đọc lượt hai lấy riêng
                        extra = Path(workdir) / "sources.zip"
                        _read_into_zip(
                            unrarlib, rar_path, extra, missing.__contains__,
                            max_total, limit_entries,
                        )
                    _append_copies(zip_path, copies, max_total, extra)
    except BaseException as exc:
        try:
            os.remove(zip_path)
        except OSError:
            pass
        if isinstance(exc, ArchiveError) or not isinstance(exc, Exception):
            raise
        kind = type(exc).__name__
        if kind == "BadRarPassword":
            raise ArchiveError(_MSG_PASSWORD) from exc
        if getattr(exc, "code", None) == _ERR_OPEN:
            raise ArchiveError(_MSG_VOLUME) from exc
        raise ArchiveError(_MSG_BROKEN) from exc


def _append_copies(zip_path: str | Path, copies, max_total: int, extra=None) -> None:
    """Chép các mục "bản sao tham chiếu" (RAR5) từ mục nguồn đã giải nén.

    ``extra`` là ZIP chứa các mục nguồn không nằm trong kết quả.
    """
    with zipfile.ZipFile(zip_path, "a", zipfile.ZIP_STORED) as zf:
        total = sum(info.file_size for info in zf.infolist())
        names = set(zf.namelist())
        with zipfile.ZipFile(extra if extra else io.BytesIO(_EMPTY_ZIP)) as others:
            for name, source in copies:
                origin = zf if source in names else others
                try:
                    info = origin.getinfo(source)
                except KeyError:
                    raise ArchiveError(_MSG_BROKEN) from None
                total += info.file_size
                if total > max_total:
                    raise ArchiveError(_MSG_TOO_BIG)
                # zipfile không cho đọc và ghi cùng lúc nên đi qua file tạm.
                with tempfile.TemporaryFile() as tmp:
                    with origin.open(info) as src:
                        while chunk := src.read(1 << 20):
                            tmp.write(chunk)
                    tmp.seek(0)
                    with zf.open(zipfile.ZipInfo(name), "w", force_zip64=True) as dst:
                        while chunk := tmp.read(1 << 20):
                            dst.write(chunk)


def ensure_zip(
    path: str | Path,
    *,
    accept: Callable[[str], bool] | None = None,
    max_total_bytes: int | None = None,
    max_entries: int | None = None,
) -> Path:
    """Không phải RAR thì trả nguyên; là RAR thì đổi sang ZIP và xóa file RAR."""
    path = Path(path)
    if not is_rar(path):
        return path
    converted = path.with_name(path.name + ".converted.zip")
    rar_to_zip(
        path, converted, accept=accept,
        max_total_bytes=max_total_bytes, max_entries=max_entries,
    )
    try:
        path.unlink()
    except OSError:
        pass
    return converted


def ensure_zip_file(
    fileobj: BinaryIO,
    *,
    accept: Callable[[str], bool] | None = None,
    max_total_bytes: int | None = None,
    max_entries: int | None = None,
) -> BinaryIO:
    """Như ``ensure_zip`` cho file đang mở; người gọi đóng cả hai."""
    if not is_rar(fileobj):
        return fileobj
    with tempfile.TemporaryDirectory() as workdir:
        rar_path = Path(workdir) / "upload.rar"
        zip_path = Path(workdir) / "upload.zip"
        position = fileobj.tell()
        fileobj.seek(0)
        with open(rar_path, "wb") as handle:
            while chunk := fileobj.read(1 << 20):
                handle.write(chunk)
        fileobj.seek(position)
        rar_to_zip(
            rar_path, zip_path, accept=accept,
            max_total_bytes=max_total_bytes, max_entries=max_entries,
        )
        result = tempfile.TemporaryFile()
        try:
            with open(zip_path, "rb") as handle:
                while chunk := handle.read(1 << 20):
                    result.write(chunk)
            result.seek(0)
        except BaseException:
            result.close()
            raise
    return result


def ensure_zip_bytes(
    data: bytes,
    *,
    accept: Callable[[str], bool] | None = None,
    max_total_bytes: int | None = None,
    max_entries: int | None = None,
) -> bytes:
    if not is_rar(data):
        return data
    with ensure_zip_file(
        io.BytesIO(data), accept=accept,
        max_total_bytes=max_total_bytes, max_entries=max_entries,
    ) as converted:
        return converted.read()
