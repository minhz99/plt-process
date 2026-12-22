"""Tiền xử lý chuỗi dòng điện dùng chung cho các bộ ước lượng ``current_char``.

Đoạn khởi động/dừng ở đầu/cuối phép đo kéo phân vị thấp xuống gần 0 và làm thiết bị
chạy ổn định bị nhận nhầm thành load/unload; một lần chuyển mức duy nhất (đổi ca)
cũng không phải chu kỳ.
"""
from __future__ import annotations

import numpy as np

TRIM_MIN_SAMPLES = 10        # chuỗi ngắn hơn: không cắt, không đếm chu kỳ (trả 0)
OFF_ABS_A = 0.1              # ngưỡng "không chạy" tuyệt đối (A)
OFF_REL = 0.05               # ngưỡng "không chạy" tương đối so với p95
BAND_LOW_REL = 0.5           # dải vận hành: [0.5·ref, 1.5·ref], ref = median phần còn lại
BAND_HIGH_REL = 1.5
TRIM_MAX_FRAC = 0.20         # mỗi đầu cắt tối đa 20% số mẫu ở bước B
LEVEL_MIN_GAP_REL = 0.20     # hai mức phải chênh ≥ 20% mức cao mới tính là hai mức
LEVEL_LOW_REL = 0.35         # ngưỡng trễ: ≤ lo + 0.35·(hi-lo) là mức thấp
LEVEL_HIGH_REL = 0.65        #             ≥ lo + 0.65·(hi-lo) là mức cao
DWELL_MIN_SAMPLES = 2        # mỗi mức phải giữ ≥ max(2, int(0.005·n)) mẫu liên tiếp
LU_MIN_TRANSITIONS = 3       # load/unload cần ≥ 3 lần chuyển mức


def trim_transients(values) -> np.ndarray:
    """Cắt đoạn không chạy và đoạn chuyển tiếp ở hai đầu chuỗi (đã bỏ NaN).

    Chỉ cắt ở đầu/cuối; xung hoặc đoạn dừng ở giữa chuỗi không đụng tới.
    """
    x = np.asarray(values, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) < TRIM_MIN_SAMPLES:
        return x

    # Bước A: bỏ đoạn không chạy ở đầu/cuối (không giới hạn độ dài)
    off = max(OFF_ABS_A, OFF_REL * np.quantile(x, 0.95))
    running = np.flatnonzero(~(x < off))
    if running.size == 0:
        return x
    y = x[running[0]:running[-1] + 1]
    if len(y) < TRIM_MIN_SAMPLES:
        return x

    # Bước B: bỏ đoạn chuyển tiếp ngoài dải vận hành ở đầu/cuối (có giới hạn)
    ref = np.median(y)
    in_band = np.flatnonzero((y >= BAND_LOW_REL * ref) & (y <= BAND_HIGH_REL * ref))
    if in_band.size == 0:
        return y
    m = len(y)
    i0, i1 = int(in_band[0]), int(in_band[-1])
    k = int(TRIM_MAX_FRAC * m)
    # Đoạn ngoài dải quá dài là chế độ vận hành thật, không cắt
    if i0 > k:
        i0 = 0
    if m - 1 - i1 > k:
        i1 = m - 1
    return y[i0:i1 + 1]


def count_level_transitions(values) -> int:
    """Đếm số lần chuyển qua lại giữa hai mức thấp/cao (có trễ và thời gian giữ tối thiểu)."""
    y = np.asarray(values, dtype=float)
    y = y[~np.isnan(y)]
    n = len(y)
    if n < TRIM_MIN_SAMPLES:
        return 0
    lo, hi = np.quantile(y, 0.10), np.quantile(y, 0.90)
    if hi <= 0 or (hi - lo) < LEVEL_MIN_GAP_REL * hi:
        return 0
    t_lo = lo + LEVEL_LOW_REL * (hi - lo)
    t_hi = lo + LEVEL_HIGH_REL * (hi - lo)

    runs: list[list] = []  # [mức, số mẫu]
    state = None
    for v in y:
        if v >= t_hi:
            state = "H"
        elif v <= t_lo:
            state = "L"
        if state is None:
            continue
        if runs and runs[-1][0] == state:
            runs[-1][1] += 1
        else:
            runs.append([state, 1])

    dwell = max(DWELL_MIN_SAMPLES, int(0.005 * n))
    levels: list[str] = []
    for level, size in runs:
        if size >= dwell and (not levels or levels[-1] != level):
            levels.append(level)
    return max(0, len(levels) - 1)
