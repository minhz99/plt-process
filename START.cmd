@echo off
cd /d "%~dp0"

call .venv\Scripts\activate.bat

echo ========================================
echo Checking and installing requirements...
echo ========================================

findstr /v /b /c:"plt-imgcore" requirements.txt > "%TEMP%\plt-req-core.txt"
python -m pip install -r "%TEMP%\plt-req-core.txt"

if errorlevel 1 (
    echo.
    echo ========================================
    echo ERROR: Requirements installation failed!
    echo Server will NOT be started.
    echo ========================================
    pause
    exit /b 1
)

python -m pip install -r requirements.txt
if errorlevel 1 (
    echo ========================================
    echo CANH BAO: khong cai duoc plt-imgcore ^(tai wheel tu GitHub that bai^).
    echo Server van khoi dong; xuat PNG se bi tu choi.
    echo ========================================
)

python -c "import plt_imgcore,sys; sys.exit(0 if hasattr(plt_imgcore,'encode_png') else 1)" >nul 2>&1
if errorlevel 1 (
    echo ========================================
    echo CANH BAO: thieu goi plt-imgcore 0.3.0 (loi Rust ma hoa PNG^).
    echo Xuat PNG se bi tu choi; JPG/WebP/AVIF van chay.
    echo Kiem tra mang/GitHub roi chay lai START.cmd.
    echo ========================================
    timeout /t 10
)

echo.
echo ========================================
echo Requirements OK!
echo Starting PLT Process Server...
echo ========================================

waitress-serve --host=0.0.0.0 --port=5525 --max-request-body-size=10737418240 app:app

pause