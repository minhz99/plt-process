pub mod color;
pub mod core;
pub mod ocr;

#[cfg(feature = "python")]
mod py {
    use pyo3::exceptions::{PyRuntimeError, PyValueError};
    use pyo3::prelude::*;
    use pyo3::types::PyBytes;

    fn panic_err() -> PyErr {
        PyRuntimeError::new_err("plt_imgcore: panic trong ma Rust")
    }

    #[pyfunction]
    #[pyo3(signature = (data, max_width, max_height, auto_orient))]
    fn convert_png(
        py: Python<'_>,
        data: &[u8],
        max_width: u32,
        max_height: u32,
        auto_orient: bool,
    ) -> PyResult<(Py<PyBytes>, u32, u32, bool, bool)> {
        let res = py.allow_threads(|| {
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                crate::core::convert_png(data, max_width, max_height, auto_orient)
            }))
        });
        match res {
            Err(_) => Err(panic_err()),
            Ok(Err(msg)) => Err(PyValueError::new_err(msg)),
            Ok(Ok(e)) => Ok((
                PyBytes::new(py, &e.data).unbind(),
                e.width,
                e.height,
                e.resized,
                e.had_exif,
            )),
        }
    }

    #[pyfunction]
    #[pyo3(signature = (raw, width, height, channels, icc=None, exif=None))]
    fn encode_png(
        py: Python<'_>,
        raw: &[u8],
        width: u32,
        height: u32,
        channels: u8,
        icc: Option<&[u8]>,
        exif: Option<&[u8]>,
    ) -> PyResult<Py<PyBytes>> {
        let res = py.allow_threads(|| {
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                crate::core::encode_png(raw, width, height, channels, icc, exif)
            }))
        });
        match res {
            Err(_) => Err(panic_err()),
            Ok(Err(msg)) => Err(PyValueError::new_err(msg)),
            Ok(Ok(v)) => Ok(PyBytes::new(py, &v).unbind()),
        }
    }

    /// Quét chữ số trên ROI xám. `templates`: (ký tự, pixel xám, rộng, cao) theo thứ tự ưu tiên.
    #[pyfunction]
    fn scan_digits(
        py: Python<'_>,
        roi: &[u8],
        width: usize,
        height: usize,
        templates: Vec<(char, Vec<u8>, usize, usize)>,
    ) -> PyResult<Option<String>> {
        let bad = |w: usize, h: usize, len: usize| w.checked_mul(h) != Some(len);
        if bad(width, height, roi.len()) || templates.iter().any(|t| bad(t.2, t.3, t.1.len())) {
            return Err(PyValueError::new_err("plt_imgcore: kich thuoc anh khong khop du lieu"));
        }
        let res = py.allow_threads(|| {
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                use crate::ocr::{Gray, Template};
                let tpls: Vec<Template> = templates
                    .iter()
                    .map(|(ch, data, w, h)| Template { ch: *ch, img: Gray { data, w: *w, h: *h } })
                    .collect();
                crate::ocr::scan_digits(&Gray { data: roi, w: width, h: height }, &tpls)
            }))
        });
        res.map_err(|_| panic_err())
    }

    /// Trang (pixel RGB 8 bit) có màu hay không.
    #[pyfunction]
    fn page_has_color(py: Python<'_>, rgb: &[u8]) -> PyResult<bool> {
        if rgb.len() % 3 != 0 {
            return Err(PyValueError::new_err("plt_imgcore: du lieu RGB khong chia het cho 3"));
        }
        let res = py.allow_threads(|| {
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| crate::color::page_has_color(rgb)))
        });
        res.map_err(|_| panic_err())
    }

    #[pyfunction]
    fn version() -> &'static str {
        env!("CARGO_PKG_VERSION")
    }

    #[pyfunction]
    fn thumbnail_size(w: u32, h: u32, max_w: u32, max_h: u32) -> Option<(u32, u32)> {
        crate::core::thumbnail_size(w, h, max_w, max_h)
    }

    #[pymodule]
    fn plt_imgcore(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(convert_png, m)?)?;
        m.add_function(wrap_pyfunction!(encode_png, m)?)?;
        m.add_function(wrap_pyfunction!(scan_digits, m)?)?;
        m.add_function(wrap_pyfunction!(page_has_color, m)?)?;
        m.add_function(wrap_pyfunction!(version, m)?)?;
        m.add_function(wrap_pyfunction!(thumbnail_size, m)?)?;
        Ok(())
    }
}
