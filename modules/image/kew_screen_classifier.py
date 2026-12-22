"""Nhận diện màn hình KEW 6315 (SD140..SD145) từ ảnh chụp 320x240. Hàm thuần, không dùng Flask."""
import os

import numpy as np
from PIL import Image

from modules.image.kew6315_layout import SCREENS

SCREEN_IDS = ("SD140", "SD141", "SD142", "SD143", "SD144", "SD145")
KEW_SIZE = (320, 240)
DEFAULT_TEMPLATES_DIR = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'static', 'kew-screens')
)
KEW_MIN_SCORE = 0.85
SD140_MIN_MARGIN = 0.05

EDGE_THRESHOLD = 60    # ngưỡng tổng |dRGB| để coi là cạnh trên ảnh mẫu
MATCH_THRESHOLD = 60   # ngưỡng tổng |dRGB| để coi là khớp mẫu
TITLE_BOX = (230, 0, 319, 20)  # x0, y0, x1, y1 (gồm cả hai đầu)

# Hộp vùng đồ thị biến động của SD142..SD145: {sid: [(x0, y0, x1, y1), ...]}
DYNAMIC_BOXES = {}

# Hộp nhãn tĩnh để phân định các cặp màn dễ nhầm: x0, y0, x1, y1 (gồm cả hai đầu)
PAIR_LABEL_BOXES = {
    ("SD144", "SD145"): ((248, 31, 269, 47), (272, 95, 319, 200), (242, 222, 319, 239)),
    ("SD142", "SD143"): ((272, 75, 319, 200), (0, 222, 159, 239)),
}

_CACHE = {}


def _norm(templates_dir):
    return os.path.normpath(templates_dir or DEFAULT_TEMPLATES_DIR)


def _edge_mask(arr):
    """Pixel khác ít nhất một láng giềng 4 hướng (tổng |dRGB| > EDGE_THRESHOLD)."""
    edge = np.zeros(arr.shape[:2], dtype=bool)
    dy = np.abs(arr[1:, :, :] - arr[:-1, :, :]).sum(axis=2) > EDGE_THRESHOLD
    dx = np.abs(arr[:, 1:, :] - arr[:, :-1, :]).sum(axis=2) > EDGE_THRESHOLD
    edge[1:, :] |= dy
    edge[:-1, :] |= dy
    edge[:, 1:] |= dx
    edge[:, :-1] |= dx
    return edge


def _static_mask(sid):
    w, h = KEW_SIZE
    mask = np.ones((h, w), dtype=bool)

    def clear(x0, y0, x1, y1):
        mask[max(0, y0):min(h - 1, y1) + 1, max(0, x0):min(w - 1, x1) + 1] = False

    clear(*TITLE_BOX)
    for ov in SCREENS.get(sid, {}).get("overlays", []):
        wc = ov.get("w_clear", 50)
        clear(ov["x"] - wc - 1, ov["y"] - 16, ov["x"] + 3, ov["y"] + 2)
    for box in DYNAMIC_BOXES.get(sid, []):
        clear(*box)
    return mask


def load_templates(templates_dir=None):
    key = _norm(templates_dir)
    if key in _CACHE:
        return _CACHE[key]
    result = {}
    for sid in SCREEN_IDS:
        path = os.path.join(key, f"{sid}.bmp")
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{sid}.bmp")
        with Image.open(path) as im:
            arr = np.array(im.convert('RGB'), dtype=np.int16)
        feat = _edge_mask(arr) & _static_mask(sid)
        result[sid] = {"arr": arr, "feat": feat, "count": int(feat.sum())}
    _CACHE[key] = result
    return result


def score_screens(img, templates_dir=None):
    if tuple(img.size) != KEW_SIZE:
        return {sid: 0.0 for sid in SCREEN_IDS}
    templates = load_templates(templates_dir)
    arr = np.array(img.convert('RGB'), dtype=np.int16)
    scores = {}
    for sid in SCREEN_IDS:
        t = templates[sid]
        if t["count"] == 0:
            scores[sid] = 0.0
            continue
        match = np.abs(arr - t["arr"]).sum(axis=2) <= MATCH_THRESHOLD
        scores[sid] = float((match & t["feat"]).sum()) / t["count"]
    return scores


def _resolve_pair(arr, best, templates):
    """Phân định lại cặp màn giống nhau, chỉ trên pixel nhãn mà hai ảnh mẫu khác nhau."""
    for pair, boxes in PAIR_LABEL_BOXES.items():
        if best not in pair:
            continue
        other = pair[1] if best == pair[0] else pair[0]
        in_box = np.zeros(arr.shape[:2], dtype=bool)
        for x0, y0, x1, y1 in boxes:
            in_box[y0:y1 + 1, x0:x1 + 1] = True
        diff = np.abs(templates[best]["arr"] - templates[other]["arr"]).sum(axis=2)
        mask = in_box & (diff > MATCH_THRESHOLD)
        if not mask.any():
            return best

        def hits(sid):
            match = np.abs(arr - templates[sid]["arr"]).sum(axis=2) <= MATCH_THRESHOLD
            return int((match & mask).sum())

        return other if hits(other) > hits(best) else best
    return best


def classify_kew_screen(img, templates_dir=None):
    if tuple(img.size) != KEW_SIZE:
        return None, 0.0
    scores = score_screens(img, templates_dir)
    best = max(SCREEN_IDS, key=lambda s: scores[s])
    best_score = scores[best]
    if best_score < KEW_MIN_SCORE:
        return None, best_score
    if best == "SD140":
        others = max(scores[s] for s in SCREEN_IDS if s != "SD140")
        if best_score - others < SD140_MIN_MARGIN:
            return None, best_score
    arr = np.array(img.convert('RGB'), dtype=np.int16)
    # Điểm trả về vẫn là của best ban đầu (luôn >= KEW_MIN_SCORE)
    return _resolve_pair(arr, best, load_templates(templates_dir)), best_score
