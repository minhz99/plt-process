"""
Module: kew6315_layout.py
Description: Định nghĩa cấu trúc bố cục (layout) của các màn hình thiết bị KEW6315.
Cung cấp tọa độ (x, y) và các thuộc tính vùng nhận dạng (overlays) cho từng loại màn hình.
"""
from __future__ import annotations


# Kích thước tham chiếu của màn hình KEW6315 (QVGA)
KEW6315_REF_WIDTH = 320
KEW6315_REF_HEIGHT = 240


def make_grid(ids: list[str], x_rights: list[int], y_bot: int, bg: str, font: str | None = None,
              dim_when: str | None = None) -> list[dict]:
    """
    Tạo một nhóm các vùng nhận dạng (overlays) theo dạng lưới ngang.

    Args:
        ids: Danh sách mã định danh các thông số.
        x_rights: Danh sách tọa độ X (cạnh phải) của từng thông số.
        y_bot: Tọa độ Y (cạnh dưới) dùng chung cho cả hàng.
        bg: Màu nền của vùng ('w' cho trắng, 'g' cho xanh/xám).
        font: Bộ chữ số ('a' mặc định, 'b', 'deg'); None = không thêm khoá font.
        dim_when: Nút ('V' hoặc 'A') mà khi được chọn thì hàng này bị mờ (chữ xám);
            None = không thêm khoá dim_when.

    Returns:
        list: Danh sách các dict cấu hình overlay.
    """
    out = [{"id": id_, "x": x, "y": y_bot, "bg": bg} for id_, x in zip(ids, x_rights)]
    if font is not None:
        for o in out:
            o["font"] = font
    if dim_when is not None:
        for o in out:
            o["dim_when"] = dim_when
    return out


def _map_sd140(overlay: dict) -> dict:
    """Helper để gán độ rộng vùng xóa mặc định cho các trường PF."""
    if overlay["id"] in ["PF1", "PF2", "PF3"]:
        overlay["w_clear"] = 55
    return overlay


def _map_thd(overlay: dict) -> dict:
    """
    Vùng ĐỌC riêng cho OCR của các ô THD: giá trị >= 100% dài 6 ký tự và lệch phải 2 px.
    ``ocr_dx``/``ocr_w`` chỉ dành cho OCR, không ảnh hưởng vùng xóa/vẽ số.
    """
    overlay["ocr_dx"] = 2
    overlay["ocr_w"] = 55
    return overlay


# ─── Định nghĩa cấu trúc các màn hình (SCREENS) ─────────────────────
# Mỗi màn hình (SDxxx) chứa danh sách các 'overlays' - vị trí các thông số
# có thể được nhận dạng OCR hoặc chèn thêm số.

SCREENS = {
    "SD140": {
        "id": "SD140",
        "overlays": list(map(_map_sd140,
            make_grid(["V1", "V2", "V3"], [94, 158, 222], 54, "w") +
            make_grid(["A1", "A2", "A3"], [94, 158, 222], 70, "g") +
            make_grid(["P1", "P2", "P3"], [94, 158, 222], 86, "w") +
            make_grid(["Q1", "Q2", "Q3"], [94, 158, 222], 102, "g") +
            make_grid(["S1", "S2", "S3"], [94, 158, 222], 118, "w") +
            make_grid(["PF1", "PF2", "PF3"], [94, 158, 222], 134, "g") +
            [
                {"id": "P", "x": 94, "y": 153, "bg": "w", "w_clear": 63},
                {"id": "freq", "alias": "f", "x": 222, "y": 153, "bg": "w"},
                {"id": "Q", "x": 94, "y": 169, "bg": "g"},
                {"id": "S", "x": 94, "y": 185, "bg": "w"},
                {"id": "PF", "x": 94, "y": 201, "bg": "g", "w_clear": 63},
                {"id": "An", "x": 222, "y": 201, "bg": "g"}
            ]
        ))
    },
    "SD141": {
        "id": "SD141",
        "overlays": [
            {"id": "V1", "x": 63, "y": 36, "bg": "w", "font": "b", "w_clear": 45},
            {"id": "Vdeg1", "x": 121, "y": 36, "bg": "w", "font": "deg", "w_clear": 42},
            {"id": "V2", "x": 63, "y": 52, "bg": "g", "font": "b", "w_clear": 45},
            {"id": "Vdeg2", "x": 121, "y": 52, "bg": "g", "font": "deg", "w_clear": 42},
            {"id": "V3", "x": 63, "y": 68, "bg": "w", "font": "b", "w_clear": 45},
            {"id": "Vdeg3", "x": 121, "y": 68, "bg": "w", "font": "deg", "w_clear": 42},
            {"id": "A1", "x": 63, "y": 87, "bg": "w", "font": "b", "w_clear": 45},
            {"id": "Adeg1", "x": 121, "y": 87, "bg": "w", "font": "deg", "w_clear": 42},
            {"id": "A2", "x": 63, "y": 103, "bg": "g", "font": "b", "w_clear": 45},
            {"id": "Adeg2", "x": 121, "y": 103, "bg": "g", "font": "deg", "w_clear": 42},
            {"id": "A3", "x": 63, "y": 119, "bg": "w", "font": "b", "w_clear": 45},
            {"id": "Adeg3", "x": 121, "y": 119, "bg": "w", "font": "deg", "w_clear": 42},
            {"id": "freq", "alias": "f", "x": 83, "y": 154, "bg": "w", "font": "b", "w_clear": 45},
            {"id": "V_unb", "alias": "V%", "x": 83, "y": 189, "bg": "g", "font": "b", "w_clear": 45},
            {"id": "A_unb", "alias": "A%", "x": 83, "y": 205, "bg": "w", "font": "b", "w_clear": 45}
        ]
    },
    "SD142": {
        "id": "SD142",
        "overlays": make_grid(["V1", "V2", "V3"], [76, 136, 196], 47, "w", font="b", dim_when="A") +
        make_grid(["A1", "A2", "A3"], [76, 136, 196], 63, "g", font="b", dim_when="V")
    },
    "SD143": {
        "id": "SD143",
        "overlays": make_grid(["V1", "V2", "V3"], [76, 136, 196], 47, "w", font="b", dim_when="A") +
        make_grid(["A1", "A2", "A3"], [76, 136, 196], 63, "g", font="b", dim_when="V")
    },
    "SD144": {
        "id": "SD144",
        "overlays": make_grid(["V1", "V2", "V3"], [76, 136, 196], 47, "w", font="b") +
        list(map(_map_thd, make_grid(["THDV1", "THDV2", "THDV3"], [76, 136, 196], 63, "g", font="b")))
    },
    "SD145": {
        "id": "SD145",
        "overlays": make_grid(["A1", "A2", "A3"], [76, 136, 196], 47, "w", font="b") +
        list(map(_map_thd, make_grid(["THDA1", "THDA2", "THDA3"], [76, 136, 196], 63, "g", font="b")))
    }
}

