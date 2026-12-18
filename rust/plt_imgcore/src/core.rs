//! Logic thuan Rust (khong phu thuoc pyo3): giai ma -> xoay EXIF -> resize Lanczos
//! -> ghep nen trang -> ma hoa JPG/PNG/WebP/AVIF.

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

pub fn has_avif() -> bool {
    cfg!(feature = "avif")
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

fn encode_jpg(rgb: &[u8], w: u32, h: u32, q: u8) -> Result<Vec<u8>, String> {
    if w > 65535 || h > 65535 {
        return Err("anh qua lon cho JPEG".into());
    }
    let mut buf = Vec::new();
    let mut enc = jpeg_encoder::Encoder::new(&mut buf, q);
    enc.set_optimized_huffman_tables(true);
    enc.set_sampling_factor(if q >= 95 {
        jpeg_encoder::SamplingFactor::R_4_4_4
    } else {
        jpeg_encoder::SamplingFactor::R_4_2_0
    });
    enc.encode(rgb, w as u16, h as u16, jpeg_encoder::ColorType::Rgb)
        .map_err(|e| e.to_string())?;
    Ok(buf)
}

fn encode_png(raw: &[u8], w: u32, h: u32, alpha: bool) -> Result<Vec<u8>, String> {
    use image::codecs::png::{CompressionType, FilterType as PngFilter, PngEncoder};
    use image::{ExtendedColorType, ImageEncoder};
    let mut buf = Vec::new();
    let enc = PngEncoder::new_with_quality(&mut buf, CompressionType::Fast, PngFilter::Adaptive);
    let ct = if alpha { ExtendedColorType::Rgba8 } else { ExtendedColorType::Rgb8 };
    enc.write_image(raw, w, h, ct).map_err(|e| e.to_string())?;
    let mut o = oxipng::Options::from_preset(2);
    o.bit_depth_reduction = false;
    o.color_type_reduction = false;
    o.palette_reduction = false;
    o.grayscale_reduction = false;
    o.optimize_alpha = false;
    o.scale_16 = false;
    o.strip = oxipng::StripChunks::None;
    match oxipng::optimize_from_memory(&buf, &o) {
        Ok(v) => Ok(v),
        Err(_) => Ok(buf),
    }
}

fn encode_webp(raw: &[u8], w: u32, h: u32, alpha: bool, q: u8) -> Result<Vec<u8>, String> {
    let enc = if alpha {
        webp::Encoder::from_rgba(raw, w, h)
    } else {
        webp::Encoder::from_rgb(raw, w, h)
    };
    let mut cfg = webp::WebPConfig::new().map_err(|_| "WebPConfig".to_string())?;
    cfg.lossless = 0;
    cfg.quality = q as f32;
    cfg.method = 4;
    let out = enc
        .encode_advanced(&cfg)
        .map_err(|e| format!("webp: {:?}", e))?;
    Ok(out.to_vec())
}

#[cfg(feature = "avif")]
fn encode_avif(raw: &[u8], w: u32, h: u32, alpha: bool, q: u8) -> Result<Vec<u8>, String> {
    use rgb::FromSlice;
    let enc = ravif::Encoder::new()
        .with_quality(q as f32)
        .with_alpha_quality(q as f32)
        .with_speed(6);
    let (w, h) = (w as usize, h as usize);
    let res = if alpha {
        enc.encode_rgba(ravif::Img::new(raw.as_rgba(), w, h))
    } else {
        enc.encode_rgb(ravif::Img::new(raw.as_rgb(), w, h))
    };
    res.map(|r| r.avif_file).map_err(|e| e.to_string())
}

#[cfg(not(feature = "avif"))]
fn encode_avif(_: &[u8], _: u32, _: u32, _: bool, _: u8) -> Result<Vec<u8>, String> {
    Err("avif khong duoc bat".into())
}

pub fn convert(
    data: &[u8],
    fmt: &str,
    quality: u8,
    max_w: u32,
    max_h: u32,
    auto_orient: bool,
) -> Result<Encoded, String> {
    if !matches!(fmt, "jpg" | "png" | "webp" | "avif") {
        return Err(format!("dinh dang khong ho tro: {fmt}"));
    }
    if fmt == "avif" && !has_avif() {
        return Err("avif khong duoc bat".into());
    }
    let q = quality.clamp(1, 100);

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
        (img.to_rgba8().into_raw(), PixelType::U8x4, 4usize)
    } else {
        (img.to_rgb8().into_raw(), PixelType::U8x3, 3usize)
    };
    drop(img);

    if let Some((nw, nh)) = thumbnail_size(w, h, max_w, max_h) {
        raw = resize_raw(raw, w, h, nw, nh, pt)?;
        w = nw;
        h = nh;
    }
    let resized = (w, h) != (w0, h0);

    let out = if fmt == "jpg" {
        if has_alpha {
            let mut rgb = Vec::with_capacity(w as usize * h as usize * 3);
            for px in raw.chunks_exact(4) {
                let a = px[3] as u32;
                for &c in &px[..3] {
                    rgb.push(((c as u32 * a + 255 * (255 - a) + 127) / 255) as u8);
                }
            }
            encode_jpg(&rgb, w, h, q)?
        } else {
            encode_jpg(&raw, w, h, q)?
        }
    } else {
        debug_assert_eq!(raw.len(), w as usize * h as usize * ch);
        match fmt {
            "png" => encode_png(&raw, w, h, has_alpha)?,
            "webp" => encode_webp(&raw, w, h, has_alpha, q)?,
            _ => encode_avif(&raw, w, h, has_alpha, q)?,
        }
    };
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

    #[test]
    fn each_format_rgb_and_rgba() {
        for (src, alpha) in [(png_rgb(64, 48), false), (png_rgba(64, 48), true)] {
            for fmt in ["jpg", "png", "webp", "avif"] {
                let e = convert(&src, fmt, 80, 0, 0, true).unwrap_or_else(|m| panic!("{fmt}: {m}"));
                assert_eq!((e.width, e.height), (64, 48), "{fmt} alpha={alpha}");
                assert!(!e.resized);
                assert!(!e.data.is_empty());
            }
        }
    }

    #[test]
    fn resize_and_errors() {
        let e = convert(&png_rgb(400, 300), "jpg", 80, 100, 0, true).unwrap();
        assert_eq!((e.width, e.height, e.resized), (100, 75, true));
        assert!(convert(b"garbage", "jpg", 80, 0, 0, true).is_err());
        assert!(convert(&png_rgb(8, 8), "gif", 80, 0, 0, true).is_err());
    }
}
