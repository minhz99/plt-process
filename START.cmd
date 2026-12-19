@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\activate.bat" (
    echo Chua co .venv - dang tao moi truong ao...
    python -m venv .venv
    if errorlevel 1 (
        echo ========================================
        echo ERROR: Khong tao duoc .venv ^(kiem tra Python 3.9+ tren PATH^).
        echo ========================================
        pause
        exit /b 1
    )
)

call .venv\Scripts\activate.bat

set "REQ_HASH="
for /f "usebackq delims=" %%H in (`python -c "import hashlib;print(hashlib.sha256(open('requirements.txt','rb').read()).hexdigest())"`) do set "REQ_HASH=%%H"
set "OLD_HASH="
if exist ".venv\.req-hash" set /p OLD_HASH=<".venv\.req-hash"
set "NEED_INSTALL=1"
if defined REQ_HASH if "%REQ_HASH%"=="%OLD_HASH%" set "NEED_INSTALL=0"

if "%NEED_INSTALL%"=="0" (
    echo requirements.txt khong doi - bo qua pip install.
)
if "%NEED_INSTALL%"=="1" (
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
        echo Server van khoi dong; xuat PNG, OCR chu so KEW va tach file in PDF se bi tu choi.
        echo ========================================
    ) else (
        if defined REQ_HASH (>".venv\.req-hash" echo %REQ_HASH%)
    )
)

python -c "import plt_imgcore,sys; sys.exit(0 if all(hasattr(plt_imgcore,n) for n in ('encode_png','scan_digits','page_has_color')) else 1)" >nul 2>&1
if errorlevel 1 (
    echo ========================================
    echo CANH BAO: thieu goi plt-imgcore 0.3.0 ^(loi Rust PNG/OCR/mau PDF^).
    echo Xuat PNG, OCR chu so KEW va tach file in PDF se bi tu choi; JPG/WebP/AVIF van chay.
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