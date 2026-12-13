"""Chuyển Word (.docx/.doc) sang PDF.

Backend ưu tiên: Microsoft Word qua COM (pywin32); dự phòng: LibreOffice (soffice).
Dùng như thư viện (`convert_docx_to_pdf`) hoặc CLI:
    python -m modules.office.docx_to_pdf <tệp|thư mục> [-o đích] [--timeout giây]
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WORD_EXTENSIONS = {'.docx', '.doc'}
WD_EXPORT_FORMAT_PDF = 17          # wdExportFormatPDF / wdFormatPDF
MSO_AUTOMATION_SECURITY_FORCE_DISABLE = 3   # msoAutomationSecurityForceDisable
WORD_DUMMY_PASSWORD = '__x__'               # mật khẩu giả: tệp có mật khẩu -> Open lỗi ngay thay vì hiện hộp thoại
DEFAULT_TIMEOUT = 180              # giây, cho LibreOffice
WINDOWS_SOFFICE_PATHS = (
    r'C:\Program Files\LibreOffice\program\soffice.exe',
    r'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
)


class DocxToPdfError(RuntimeError):
    """Chuyển đổi thất bại (backend có nhưng lỗi)."""


class BackendUnavailableError(DocxToPdfError):
    """Không có Word lẫn LibreOffice."""


# ── Backend ──────────────────────────────────────────────────────────────────

def _convert_with_word(src: Path, dst: Path) -> None:
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        raise BackendUnavailableError("Chưa cài pywin32 / không có Microsoft Word")

    pythoncom.CoInitialize()
    app = None
    doc = None
    try:
        try:
            app = win32com.client.DispatchEx('Word.Application')
        except Exception as e:
            raise BackendUnavailableError(f"Không khởi động được Microsoft Word: {e}")
        app.Visible = False
        app.DisplayAlerts = 0
        try:
            app.AutomationSecurity = MSO_AUTOMATION_SECURITY_FORCE_DISABLE
        except Exception as e:
            raise DocxToPdfError(f"Không tắt được macro của Microsoft Word, từ chối mở tệp: {e}")
        doc = app.Documents.Open(
            str(src),
            ReadOnly=True,
            ConfirmConversions=False,
            AddToRecentFiles=False,
            PasswordDocument=WORD_DUMMY_PASSWORD,
            PasswordTemplate=WORD_DUMMY_PASSWORD,
            OpenAndRepair=False,
            NoEncodingDialog=True,
        )
        doc.ExportAsFixedFormat(OutputFileName=str(dst), ExportFormat=WD_EXPORT_FORMAT_PDF)
        if not dst.exists():
            raise DocxToPdfError("Word không tạo được tệp PDF")
    finally:
        if doc is not None:
            try:
                doc.Close(SaveChanges=0)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def _find_soffice():
    for name in ('soffice', 'libreoffice'):
        found = shutil.which(name)
        if found:
            return found
    for p in WINDOWS_SOFFICE_PATHS:
        if os.path.isfile(p):
            return p
    return None


def _convert_with_libreoffice(soffice: str, src: Path, dst: Path, timeout: int) -> None:
    with tempfile.TemporaryDirectory() as outdir, tempfile.TemporaryDirectory() as profile_dir:
        cmd = [
            soffice,
            f'-env:UserInstallation={Path(profile_dir).as_uri()}',
            '--headless', '--convert-to', 'pdf',
            '--outdir', outdir, str(src),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise DocxToPdfError(f"LibreOffice quá thời gian ({timeout}s) khi chuyển {src.name}")
        except OSError as e:
            raise DocxToPdfError(f"Không chạy được LibreOffice: {e}")

        out = Path(outdir) / f"{src.stem}.pdf"
        if proc.returncode != 0 or not out.exists():
            stderr = proc.stderr
            if isinstance(stderr, bytes):
                stderr = stderr.decode('utf-8', errors='replace')
            stderr = (stderr or '').strip()[:300]
            raise DocxToPdfError(
                f"LibreOffice chuyển đổi thất bại (mã {proc.returncode}): {stderr}")

        if dst.exists():
            dst.unlink()
        shutil.move(str(out), str(dst))


# ── Hàm công khai ────────────────────────────────────────────────────────────

def convert_docx_to_pdf(src, dst=None, *, timeout: int = DEFAULT_TIMEOUT) -> str:
    src_p = Path(src)
    if not src_p.is_file():
        raise FileNotFoundError(f"Không tìm thấy tệp Word: {src}")
    if src_p.name.startswith('~$'):
        raise ValueError(f"Bỏ qua tệp tạm của Word: {src_p.name}")
    if src_p.suffix.lower() not in WORD_EXTENSIONS:
        raise ValueError(f"Chỉ hỗ trợ tệp .docx hoặc .doc: {src_p.name}")

    src_abs = src_p.resolve()
    if dst is None:
        dst_abs = src_abs.with_name(f"{src_abs.stem}.pdf")
    else:
        d = Path(dst)
        if d.is_dir():
            dst_abs = d.resolve() / f"{src_abs.stem}.pdf"
        else:
            dst_abs = d.resolve()
            dst_abs.parent.mkdir(parents=True, exist_ok=True)

    if dst_abs == src_abs:
        raise ValueError(f"Tệp PDF đích trùng với tệp nguồn: {src_p.name}")
    if dst_abs.is_dir():
        raise ValueError(f"Đường dẫn PDF đích là một thư mục: {dst_abs}")
    try:
        dst_abs.unlink(missing_ok=True)
    except OSError as e:
        raise DocxToPdfError(f"Không xóa được tệp PDF cũ (có thể đang mở): {dst_abs}: {e}")

    word_unavailable = False
    word_error = None
    try:
        _convert_with_word(src_abs, dst_abs)
        if dst_abs.exists():
            return str(dst_abs)
        word_error = "Word không tạo được tệp PDF"
    except BackendUnavailableError:
        word_unavailable = True
    except Exception as e:
        word_error = str(e)

    soffice = _find_soffice()
    if soffice is None:
        if word_unavailable:
            raise BackendUnavailableError(
                "Không tìm thấy Microsoft Word (pywin32) hoặc LibreOffice để chuyển DOCX sang PDF. "
                "Hãy cài Microsoft Word kèm pywin32, hoặc cài LibreOffice (soffice) vào PATH / "
                "thư mục mặc định.")
        raise DocxToPdfError(
            f"Word chuyển đổi thất bại: {word_error}; không có LibreOffice để thử lại.")

    try:
        _convert_with_libreoffice(soffice, src_abs, dst_abs, timeout)
    except DocxToPdfError as e:
        if word_error:
            raise DocxToPdfError(f"Word lỗi: {word_error}; {e}")
        raise
    return str(dst_abs)


# ── CLI ──────────────────────────────────────────────────────────────────────

def collect_word_files(folder) -> list:
    folder = Path(folder)
    files = [
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in WORD_EXTENSIONS and not p.name.startswith('~$')
    ]
    return sorted(files, key=lambda p: p.name)


def resolve_target_conflicts(files):
    """Trả (giữ_lại, bỏ_qua). bỏ_qua là danh sách (tệp_bị_bỏ, tệp_được_giữ)."""
    groups = {}
    for p in files:
        groups.setdefault(p.stem.lower(), []).append(p)
    keep_set = set()
    kept_for = {}
    for key, group in groups.items():
        best = group[0]
        for p in group[1:]:
            if best.suffix.lower() != '.docx' and p.suffix.lower() == '.docx':
                best = p
        keep_set.add(best)
        kept_for[key] = best
    kept = [p for p in files if p in keep_set]
    skipped = [(p, kept_for[p.stem.lower()]) for p in files if p not in keep_set]
    return kept, skipped


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Chuyển Word (.docx/.doc) sang PDF")
    parser.add_argument('input', help="Tệp .docx/.doc hoặc thư mục chứa tệp Word")
    parser.add_argument('-o', '--output', default=None,
                        help="Tệp PDF đích (nếu input là tệp) hoặc thư mục đích (nếu input là thư mục)")
    parser.add_argument('--timeout', type=int, default=DEFAULT_TIMEOUT,
                        help=f"Timeout LibreOffice, giây (mặc định {DEFAULT_TIMEOUT})")
    args = parser.parse_args(argv)

    inp = Path(args.input)
    if not inp.exists():
        print(f"Lỗi: Không tìm thấy đường dẫn: {args.input}", file=sys.stderr)
        return 2

    if inp.is_file():
        try:
            out = convert_docx_to_pdf(inp, args.output, timeout=args.timeout)
        except (ValueError, FileNotFoundError, DocxToPdfError) as e:
            print(f"Lỗi: {e}", file=sys.stderr)
            return 1
        print(out)
        return 0

    files = collect_word_files(inp)
    if not files:
        print(f"Không có tệp Word (.docx/.doc) nào trong thư mục: {args.input}", file=sys.stderr)
        return 2

    files, skipped = resolve_target_conflicts(files)
    for dropped, kept in skipped:
        print(f"Cảnh báo: bỏ qua {dropped.name} vì trùng tên PDF đích với {kept.name} (ưu tiên .docx)",
              file=sys.stderr)

    outdir = None
    if args.output:
        outdir = Path(args.output)
        outdir.mkdir(parents=True, exist_ok=True)

    ok = 0
    for f in files:
        try:
            dst = (outdir / f"{f.stem}.pdf") if outdir else None
            out = convert_docx_to_pdf(f, dst, timeout=args.timeout)
            print(out)
            ok += 1
        except BackendUnavailableError as e:
            print(f"Lỗi: {e}", file=sys.stderr)
            print(f"Đã chuyển {ok}/{len(files)} tệp")
            return 1
        except (ValueError, FileNotFoundError, DocxToPdfError) as e:
            print(f"Lỗi ({f.name}): {e}", file=sys.stderr)

    print(f"Đã chuyển {ok}/{len(files)} tệp")
    return 0 if ok == len(files) else 1


if __name__ == '__main__':
    sys.exit(main())
