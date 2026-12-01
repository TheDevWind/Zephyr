@echo off
rem Construit l'installateur sur ton PC (necessite Inno Setup 6 : https://jrsoftware.org/isdl.php)
cd /d "%~dp0"
py -m pip install pyinstaller
py tools\make_assets.py
py -m PyInstaller --noconfirm --onedir --windowed --name Zephyr --icon assets\zephyr.ico --add-data "assets;assets" --add-data "scenarios;scenarios" --collect-all customtkinter --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 main.py
for /f %%v in ('py -c "from version import __version__; print(__version__)"') do set VER=%%v
"%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" /DMyAppVersion=%VER% installer.iss
echo.
echo Installateur cree : dist\Zephyr-Setup-%VER%.exe
pause
