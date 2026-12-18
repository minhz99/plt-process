//! Logic thuan Rust (khong phu thuoc pyo3): giai ma -> xoay EXIF -> resize Lanczos
//! -> ma hoa PNG (oxipng). Chi con PNG.

use std::io::Cursor;

use fast_image_resize::images::Image as FirImage;
use fast_image_resize::{FilterType, PixelType, ResizeAlg, ResizeOptions, Resizer};
use image::{DynamicImage, ImageDecoder, ImageReader};

pub struct Encoded {
    pub data: Vec<u8>,
    pub width: u32,
    pub height: u32,
    pub resized: bool,
    pub had_exif: bool,
}

fn round_aspect(num: f64, key: impl Fn(f64) -> f64) -> u32 {
    let f = num.floor();
    let c = num.ceil();
    // hoa thi lay floor (giong min() cua Python)
    let best = if key(c) < key(f) { c } else { f };
    if best < 1.0 {
        1
    } else {
        best as u32
    }
}

/// Port `preserve_aspect_ratio` cua Pillow `Image.thumbnail`. None = khong resize.
pub fn thumbnail_size(w: u32, h: u32, max_w: u32, max_h: u32) -> Option<(u32, u32)> {
    if w == 0 || h == 0 {
        return None;
    }
    let x = if max_w > 0 { max_w } else { w };
    let y = if max_h > 0 { max_h } else { h };
    if x >= w && y >= h {
        return None;
    }
    let aspect = w as f64 / h as f64;
    let (mut nx, mut ny) = (x, y);
    if x as f64 / y as f64 >= aspect {
        let yf = y as f64;
        nx = round_aspect(yf * aspect, |n| (aspect - n / yf).abs());
    } else {
        let xf = x as f64;
        ny = round_aspect(xf / aspect, |n| if n == 0.0 { 0.0 } else { (aspect - xf / n).abs() });
    }
    if (nx, ny) == (w, h) {
        None
    } else {
        Some((nx, ny))
    }
}

fn resize_raw(
    buf: Vec<u8>,
    w: u32,
    h: u32,
    nw: u32,
    nh: u32,
    pt: PixelType,
) -> Result<Vec<u8>, String> {
    let src = FirImage::from_vec_u8(w, h, buf, pt).map_err(|e| e.to_string())?;
    let mut dst = FirImage::new(nw, nh, pt);
    let opts = ResizeOptions::new().resize_alg(ResizeAlg::Convolution(FilterType::Lanczos3));
    Resizer::new()
        .resize(&src, &mut dst, &opts)
        .map_err(|e| e.to_string())?;
    Ok(dst.into_vec())
}

/// Ma hoa PNG tu pixel tho RGB8/RGBA8 bang oxipng, giu nguyen mau (khong giam mau).
/// `icc` -> chunk iCCP, `exif` -> chunk eXIf (bo tien to `Exif\0\0` neu co).
pub fn encode_png(
    raw: &[u8],
    w: u32,
    h: u32,
    channels: u8,
    icc: Option<&[u8]>,
    exif: Option<&[u8]>,
) -> Result<Vec<u8>, String> {
    use oxipng::{BitDepth, ColorType, Options, RawImage, StripChunks};

    let color = match channels {
        3 => ColorType::RGB { transparent_color: None },
        4 => ColorType::RGBA,
        _ => return Err("channels phai la 3 hoac 4".into()),
    };
    if w == 0 || h == 0 {
        return Err("kich thuoc anh bang 0".into());
    }
    let expected = (w as u64)
        .checked_mul(h as u64)
        .and_then(|v| v.checked_mul(channels as u64));
    if expected != Some(raw.len() as u64) {
        return Err("do dai raw khong khop w*h*channels".into());
    }

    let mut img = RawImage::new(w, h, color, BitDepth::Eight, raw.to_vec())
        .map_err(|e| e.to_string())?;
    if let Some(p) = icc.filter(|p| !p.is_empty()) {
        img.add_icc_profile(p);
    }
    if let Some(x) = exif.filter(|x| !x.is_empty()) {
        let tiff = x.strip_prefix(b"Exif\0\0".as_slice()).unwrap_or(x);
        if !tiff.is_empty() {
            img.add_png_chunk(*b"eXIf", tiff.to_vec());
        }
    }

    let mut o = Options::from_preset(2);
    o.bit_depth_reduction = false;
    o.color_type_reduction = false;
    o.palette_reduction = false;
    o.grayscale_reduction = false;
    o.optimize_alpha = false;
    o.scale_16 = false;
    o.strip = StripChunks::None;
    img.create_optimized_png(&o).map_err(|e| e.to_string())
}

pub fn convert_png(
    data: &[u8],
    max_w: u32,
    max_h: u32,
    auto_orient: bool,
) -> Result<Encoded, String> {
    let reader = ImageReader::new(Cursor::new(data))
        .with_guessed_format()
        .map_err(|e| e.to_string())?;
    let mut decoder = reader.into_decoder().map_err(|e| e.to_string())?;
    let had_exif = matches!(decoder.exif_metadata(), Ok(Some(ref v)) if !v.is_empty());
    let orientation = decoder
        .orientation()
        .unwrap_or(image::metadata::Orientation::NoTransforms);
    let mut img = DynamicImage::from_decoder(decoder).map_err(|e| e.to_string())?;
    if auto_orient {
        img.apply_orientation(orientation);
    }

    let has_alpha = img.color().has_alpha();
    let (w0, h0) = (img.width(), img.height());
    let (mut w, mut h) = (w0, h0);
    let (mut raw, pt, ch) = if has_alpha {
        (img.to_rgba8().into_raw(), PixelType::U8x4, 4u8)
    } else {
        (img.to_rgb8().into_raw(), PixelType::U8x3, 3u8)
    };
    drop(img);

    if let Some((nw, nh)) = thumbnail_size(w, h, max_w, max_h) {
        raw = resize_raw(raw, w, h, nw, nh, pt)?;
        w = nw;
        h = nh;
    }
    let resized = (w, h) != (w0, h0);
    let out = encode_png(&raw, w, h, ch, None, None)?;
    Ok(Encoded { data: out, width: w, height: h, resized, had_exif })
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::{ImageFormat, RgbImage, RgbaImage};

    #[test]
    fn thumb_cases() {
        assert_eq!(thumbnail_size(400, 300, 100, 0), Some((100, 75)));
        assert_eq!(thumbnail_size(300, 400, 100, 100), Some((75, 100)));
        assert_eq!(thumbnail_size(1000, 1, 10, 10), Some((10, 1)));
        assert_eq!(thumbnail_size(50, 50, 100, 100), None);
        assert_eq!(thumbnail_size(50, 50, 0, 0), None);
    }

    fn png_rgb(w: u32, h: u32) -> Vec<u8> {
        let img = RgbImage::from_fn(w, h, |x, y| image::Rgb([(x * 3) as u8, (y * 5) as u8, 90]));
        let mut c = Cursor::new(Vec::new());
        DynamicImage::ImageRgb8(img).write_to(&mut c, ImageFormat::Png).unwrap();
        c.into_inner()
    }

    fn png_rgba(w: u32, h: u32) -> Vec<u8> {
        let img = RgbaImage::from_fn(w, h, |x, y| image::Rgba([(x * 3) as u8, (y * 5) as u8, 90, 128]));
        let mut c = Cursor::new(Vec::new());
        DynamicImage::ImageRgba8(img).write_to(&mut c, ImageFormat::Png).unwrap();
        c.into_inner()
    }

    fn contains(hay: &[u8], needle: &[u8]) -> bool {
        hay.windows(needle.len()).any(|w| w == needle)
    }

    #[test]
    fn convert_png_rgb_and_rgba() {
        for (src, ct) in [(png_rgb(64, 48), 2u8), (png_rgba(64, 48), 6u8)] {
            let e = convert_png(&src, 0, 0, true).unwrap();
            assert_eq!((e.width, e.height), (64, 48));
            assert!(!e.resized);
            assert_eq!(&e.data[..8], b"\x89PNG\r\n\x1a\n");
            assert_eq!(e.data[25], ct);
        }
    }

    #[test]
    fn resize_and_errors() {
        let e = convert_png(&png_rgb(400, 300), 100, 0, true).unwrap();
        assert_eq!((e.width, e.height, e.resized), (100, 75, true));
        assert!(convert_png(b"garbage", 0, 0, true).is_err());
    }

    #[test]
    fn encode_png_errors() {
        assert!(encode_png(&[0u8; 10], 2, 2, 3, None, None).is_err());
        assert!(encode_png(&[0u8; 8], 2, 2, 2, None, None).is_err());
        assert!(encode_png(&[], 0, 0, 3, None, None).is_err());
    }

    #[test]
    fn encode_png_icc_exif() {
        let raw = vec![7u8; 4 * 4 * 3];
        let icc = vec![1u8; 128];
        let mut exif = b"Exif\0\0".to_vec();
        exif.extend_from_slice(b"II*\0\x08\0\0\0\0\0");
        let out = encode_png(&raw, 4, 4, 3, Some(&icc), Some(&exif)).unwrap();
        assert!(contains(&out, b"iCCP"));
        assert!(contains(&out, b"eXIf"));
        assert!(!contains(&out, b"Exif\0\0"));
        assert_eq!(out[25], 2);
        let rgba = encode_png(&vec![0u8; 4 * 4 * 4], 4, 4, 4, None, None).unwrap();
        assert_eq!(rgba[25], 6);
    }
}
