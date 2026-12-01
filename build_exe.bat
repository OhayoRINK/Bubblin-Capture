@echo off
setlocal
cd /d "%~dp0"

echo [1/4] Building Full Edition (BubblinCapture.exe - Offline OCR included)...
python -m PyInstaller --noconfirm --clean --distpath "." "BubblinCapture_Full.spec"
if errorlevel 1 (
    echo Full build failed!
    exit /b 1
)

echo [2/4] Building Lite Edition (BubblinCapture_Lite.exe - Lightweight, No OCR)...
python -m PyInstaller --noconfirm --clean --distpath "." "BubblinCapture_Lite.spec"
if errorlevel 1 (
    echo Lite build failed!
    exit /b 1
)

echo [3/4] Verifying BubblinCapture.exe --self-test...
"BubblinCapture.exe" --self-test
if errorlevel 1 (
    echo Full self-test failed!
    exit /b 1
)

echo [4/4] Verifying BubblinCapture_Lite.exe --self-test...
"BubblinCapture_Lite.exe" --self-test
if errorlevel 1 (
    echo Lite self-test failed!
    exit /b 1
)

echo Done! Generated BubblinCapture.exe (Full) and BubblinCapture_Lite.exe (Lite) in "%~dp0"
endlocal
