@echo off
chcp 936 >nul
setlocal
cd /d "%~dp0"
echo ========================================
echo   MediaKit 便携目录版
echo ========================================
echo [1/4] Checking dependencies...
python -m pip install -r requirements.txt -r requirements-build.txt -q
if errorlevel 1 goto :failed
echo [2/4] Checking FFmpeg and fonts...
for %%F in (ffmpeg.exe ffprobe.exe) do (
    if not exist "ffmpeg_bin\%%F" (
        echo Missing %%F. Run install_ffmpeg.bat first.
        goto :failed
    )
)
set "FONT_DATA="
if exist "msyh.ttc" set FONT_DATA=--add-data "msyh.ttc;."
echo [3/4] Generating icon...
python make_app_icon.py
if errorlevel 1 goto :failed
echo [4/4] Building...
set "OUTPUT=dist"
if exist "dist\MediaKit" set "OUTPUT=dist\release-%RANDOM%-%RANDOM%"
python -m PyInstaller --noconsole --onedir --noupx --distpath "%OUTPUT%" --exclude-module pandas --exclude-module IPython --exclude-module jedi --exclude-module pytest --exclude-module matplotlib --exclude-module scipy --exclude-module tkinter --exclude-module notebook --exclude-module torch --exclude-module PyQt5 --exclude-module PyQt6 --name MediaKit --icon assets/mediakit.ico --add-data "assets;assets" --add-data "ffmpeg_bin;ffmpeg_bin" %FONT_DATA% --hidden-import pypdf --hidden-import pypdf.constants --hidden-import pymupdf --hidden-import fitz --hidden-import reportlab --hidden-import reportlab.pdfgen.canvas --hidden-import reportlab.pdfbase._fontdata --hidden-import PIL --hidden-import win32com --hidden-import win32com.client --hidden-import pythoncom --hidden-import flv_hevc_fix --clean main.py
if errorlevel 1 goto :failed
echo ========================================
echo   Build complete!
echo   Output: %OUTPUT%\MediaKit\MediaKit.exe
echo ========================================
pause
exit /b 0
:failed
echo Build failed!
pause
exit /b 1
