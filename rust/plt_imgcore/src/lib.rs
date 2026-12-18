pub mod core;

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
        m.add_function(wrap_pyfunction!(version, m)?)?;
        m.add_function(wrap_pyfunction!(thumbnail_size, m)?)?;
        Ok(())
    }
}
