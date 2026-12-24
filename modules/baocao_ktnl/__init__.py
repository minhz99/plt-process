"""Hồ sơ dự án kiểm toán năng lượng và ghép báo cáo Word đủ 7 chương."""
from __future__ import annotations

__all__ = ["xuat_bao_cao", "KetQua"]


def __getattr__(name: str):
    # nạp chậm: lệnh `tao`, `kiem` không cần kéo theo matplotlib và python-docx
    if name in __all__:
        from modules.baocao_ktnl import ghep
        return getattr(ghep, name)
    raise AttributeError(name)
