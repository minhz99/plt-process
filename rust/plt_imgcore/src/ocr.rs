//! Quét chữ số ảnh KEW bằng template matching. Đây là đường duy nhất (không còn bản Python
//! dự phòng), gọi qua `_scan_digits_rtl` trong modules/image/ocr_kew.py. Kết quả được khoá
//! bằng golden ở tests/test_ocr_rust.py; đổi thuật toán thì phải cập nhật golden có chủ đích.

const MATCH_THRESHOLD: f64 = 0.70;
const MINUS_THRESHOLD: f64 = 0.92;
const SPACING_WIDE: i64 = 1; // khi rộng chữ >= 8
const SPACING_NARROW: i64 = 2;
const SHIFTS: [i64; 11] = [0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5];

/// Ảnh xám 8 bit, hàng nối tiếp.
pub struct Gray<'a> {
    pub data: &'a [u8],
    pub w: usize,
    pub h: usize,
}

pub struct Template<'a> {
    pub ch: char,
    pub img: Gray<'a>,
}

/// Cộng pairwise đúng thứ tự `sum` float64 của numpy, để điểm số khớp từng bit với golden
/// ở tests/test_ocr_rust.py (golden sinh từ bản numpy cũ, nay đã xoá).
fn pairwise_sum(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        a.iter().fold(0.0, |s, v| s + v)
    } else if n <= 128 {
        let mut r = [0.0f64; 8];
        r.copy_from_slice(&a[..8]);
        let mut i = 8;
        while i < n - n % 8 {
            for k in 0..8 {
                r[k] += a[i + k];
            }
            i += 8;
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while i < n {
            res += a[i];
            i += 1;
        }
        res
    } else {
        let mut n2 = n / 2;
        n2 -= n2 % 8;
        pairwise_sum(&a[..n2]) + pairwise_sum(&a[n2..])
    }
}

/// Điểm tương đồng giữa dải ROI bắt đầu ở cột `x0` (rộng bằng template) và template.
fn match_score(roi: &Gray, x0: usize, tpl: &Gray, buf: &mut Vec<f64>) -> f64 {
    if roi.h < tpl.h || tpl.w == 0 || tpl.h == 0 {
        return 0.0;
    }
    let top = (roi.h - tpl.h) / 2;
    buf.clear();
    for y in 0..tpl.h {
        let start = (top + y) * roi.w + x0;
        let r_row = &roi.data[start..start + tpl.w];
        let t_row = &tpl.data[y * tpl.w..(y + 1) * tpl.w];
        for (&r, &t) in r_row.iter().zip(t_row) {
            let diff = (r as f64 - t as f64).abs();
            let weight = if t < 128 { 1.4 } else { 1.0 };
            let missing = if t < 100 && r > 160 { 1.4 } else { 1.0 };
            let extra = if t > 180 && r < 100 { 1.2 } else { 1.0 };
            buf.push(diff * weight * missing * extra);
        }
    }
    1.0 - (pairwise_sum(buf) / buf.len() as f64) / 255.0
}

fn is_number(s: &str) -> bool {
    let s = s.strip_prefix('-').unwrap_or(s);
    let digits = |p: &str| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit());
    match s.split_once('.') {
        Some((a, b)) => digits(a) && digits(b),
        None => digits(s),
    }
}

/// Quét từ phải sang trái; trả chuỗi số hoặc None.
pub fn scan_digits(roi: &Gray, templates: &[Template]) -> Option<String> {
    let roi_w = roi.w as i64;
    let mut chars: Vec<char> = Vec::new();
    let mut cursor = roi_w;
    let mut buf = Vec::with_capacity(128);

    while cursor > 2 {
        let mut best: Option<(char, i64, i64)> = None; // (ký tự, độ rộng, độ dịch)
        let mut best_score = MATCH_THRESHOLD;

        for shift in SHIFTS {
            let current = cursor + shift;
            if current > roi_w {
                continue;
            }
            for t in templates {
                let tw = t.img.w as i64;
                let x0 = current - tw;
                if x0 < 0 {
                    continue;
                }
                if t.ch == '-' && (chars.is_empty() || current < cursor - 3) {
                    continue;
                }
                if t.ch == '.' && (chars.is_empty() || chars.contains(&'.')) {
                    continue;
                }
                let threshold = if t.ch == '-' { MINUS_THRESHOLD } else { MATCH_THRESHOLD };
                let score = match_score(roi, x0 as usize, &t.img, &mut buf);
                if score > best_score && score > threshold {
                    best_score = score;
                    best = Some((t.ch, tw, shift));
                }
            }
        }

        match best {
            None => {
                cursor -= 1;
                if !chars.is_empty() && cursor < 4 {
                    break;
                }
            }
            Some((ch, w, shift)) => {
                chars.push(ch);
                let spacing = if w >= 8 { SPACING_WIDE } else { SPACING_NARROW };
                cursor = (cursor + shift) - (w + spacing);
            }
        }
    }

    let text: String = chars.iter().rev().collect();
    if is_number(&text) {
        return Some(text);
    }
    let cleaned = text.trim_matches('.');
    is_number(cleaned).then(|| cleaned.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn number_pattern() {
        for ok in ["0", "-12.5", "3.14"] {
            assert!(is_number(ok), "{ok}");
        }
        for bad in ["", "-", ".5", "5.", "1.2.3", "1-2"] {
            assert!(!is_number(bad), "{bad}");
        }
    }

    #[test]
    fn exact_template_is_read() {
        // Chữ giả 7x15: cột giữa đen trên nền trắng.
        let glyph: Vec<u8> = (0..105).map(|i| if i % 7 == 3 { 0 } else { 255 }).collect();
        // ROI 9x15: chữ nằm sát phải (cột 2..9), sau đó con trỏ về 0 nên chỉ đọc 1 ký tự.
        let mut roi = vec![255u8; 9 * 15];
        for y in 0..15 {
            roi[y * 9 + 2 + 3] = 0;
        }
        let tpl = [Template { ch: '1', img: Gray { data: &glyph, w: 7, h: 15 } }];
        let got = scan_digits(&Gray { data: &roi, w: 9, h: 15 }, &tpl);
        assert_eq!(got.as_deref(), Some("1"));
    }
}
