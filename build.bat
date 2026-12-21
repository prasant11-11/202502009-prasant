@echo off
REM Builds dist\GasFinder.exe on Windows
pip install -r requirements.txt
pyinstaller --onefile --windowed --name GasFinder ^
  --collect-all customtkinter --collect-all tkintermapview --collect-all pyproj app.py
echo.
echo Done: dist\GasFinder.exe
pause
