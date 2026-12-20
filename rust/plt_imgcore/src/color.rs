//! Nhận diện trang có màu. Đây là đường duy nhất (không còn bản Python dự phòng), gọi qua
//! `analyze_image_color` trong modules/pdf/pdf_api.py. Ngưỡng được khoá bằng golden ở
//! tests/test_pdf_color_rust.py; đổi ngưỡng thì phải cập nhật golden có chủ đích.

/// `rgb`: pixel RGB 8 bit nối tiếp (độ dài chia hết cho 3).
pub fn page_has_color(rgb: &[u8]) -> bool {
    let (mut chromatic, mut vivid, mut printed) = (0u64, 0u64, 0u64);
    for p in rgb.chunks_exact(3) {
        let (r, g, b) = (p[0], p[1], p[2]);
        let max = r.max(g).max(b);
        let min = r.min(g).min(b);
        // Loại nền giấy trắng tinh (min >= 250) và mực đen/rất tối (max <= 25)
        if max > 25 && min < 250 {
            let diff = max - min;
            chromatic += (diff >= 18) as u64;
            vivid += (diff >= 28) as u64;
        }
        // (r+g+b)//3 < 240  <=>  r+g+b < 720
        printed += ((r as u16 + g as u16 + b as u16) < 720) as u64;
    }
    vivid >= 15
        || chromatic >= 40
        || (printed > 0 && chromatic >= 10 && chromatic as f64 / printed as f64 >= 0.001)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn page(colored: usize, px: [u8; 3]) -> Vec<u8> {
        let mut v = vec![255u8; 1000 * 3];
        for c in v.chunks_exact_mut(3).take(colored) {
            c.copy_from_slice(&px);
        }
        v
    }

    #[test]
    fn thresholds() {
        assert!(!page_has_color(&page(0, [0, 0, 0])));
        assert!(!page_has_color(&page(500, [100, 100, 100])));
        assert!(page_has_color(&page(15, [200, 0, 0]))); // vivid
        assert!(!page_has_color(&page(9, [200, 0, 0])));
        assert!(!page_has_color(&page(39, [20, 0, 0]))); // quá tối
    }
}
