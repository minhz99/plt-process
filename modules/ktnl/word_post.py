# -*- coding: utf-8 -*-
"""
Xử lý sau khi sinh file Word: cập nhật trường, mục lục và xuất PDF.

Các thao tác này cần Microsoft Word trên máy Windows. Khi không có Word,
hàm trả về trạng thái không thực hiện được thay vì báo lỗi, để luồng sinh
báo cáo vẫn chạy bình thường.
"""
from __future__ import annotations

import os

WD_FORMAT_PDF = 17


def word_available() -> bool:
    """Kiểm tra máy có Microsoft Word điều khiển được qua COM hay không."""
    try:
        import win32com.client  # noqa: F401
    except Exception:            # noqa: BLE001
        return False
    return os.name == "nt"


def update_fields(path: str, *, export_pdf: str | None = None,
                  visible: bool = False) -> dict:
    """
    Mở file Word, cập nhật mọi trường và mục lục, lưu lại và tuỳ chọn xuất PDF.

    Trường SEQ của caption và các trường TOC chỉ hiển thị đúng số sau khi được
    cập nhật, nên bước này nên chạy trước khi gửi báo cáo cho khách hàng.

    Args:
        path: Đường dẫn file .docx.
        export_pdf: Đường dẫn file PDF muốn xuất; để None thì không xuất.
        visible: Hiện cửa sổ Word trong khi xử lý.

    Returns:
        dict: {'ok': bool, 'message': str, 'pdf': str | None}
    """
    if not word_available():
        return {"ok": False, "message": "Máy không có Microsoft Word để cập nhật trường.",
                "pdf": None}
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    word = None
    doc = None
    try:
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = bool(visible)
        word.DisplayAlerts = False
        doc = word.Documents.Open(os.path.abspath(path))

        for _ in range(2):                       # cập nhật hai lần cho số trang ổn định
            doc.Fields.Update()
            for story in doc.StoryRanges:
                story.Fields.Update()
            for toc in doc.TablesOfContents:
                toc.Update()
            for tof in doc.TablesOfFigures:
                tof.Update()
        doc.Repaginate()
        doc.Save()

        pdf_path = None
        if export_pdf:
            pdf_path = os.path.abspath(export_pdf)
            os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
            doc.ExportAsFixedFormat(pdf_path, WD_FORMAT_PDF)
        return {"ok": True, "message": "Đã cập nhật trường và mục lục.", "pdf": pdf_path}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "message": f"Lỗi khi xử lý bằng Word: {exc}", "pdf": None}
    finally:
        try:
            if doc is not None:
                doc.Close(SaveChanges=0)
        except Exception:                        # noqa: BLE001
            pass
        try:
            if word is not None:
                word.Quit()
        except Exception:                        # noqa: BLE001
            pass
        pythoncom.CoUninitialize()


def merge_docx(paths: list[str], out_path: str) -> dict:
    """
    Ghép nhiều file Word thành một, giữ nguyên định dạng của từng phần.

    Dùng docxcompose nếu có; nếu không thì trả về trạng thái không ghép được.
    """
    paths = [p for p in paths if p and os.path.isfile(p)]
    if not paths:
        return {"ok": False, "message": "Không có file nào để ghép."}
    if len(paths) == 1:
        return {"ok": False, "message": "Chỉ có một file, không cần ghép."}
    try:
        from docx import Document
        from docxcompose.composer import Composer
    except Exception:                            # noqa: BLE001
        return {"ok": False, "message": "Thiếu thư viện docxcompose để ghép file."}
    try:
        master = Document(paths[0])
        composer = Composer(master)
        for p in paths[1:]:
            composer.append(Document(p))
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        composer.save(out_path)
        return {"ok": True, "message": "Đã ghép các phần báo cáo.", "file": out_path}
    except Exception as exc:                     # noqa: BLE001
        return {"ok": False, "message": f"Lỗi khi ghép file: {exc}"}
