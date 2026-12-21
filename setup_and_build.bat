@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "PY="
for /f "delims=" %%i in ('where python 2^>nul ^| findstr /v /i "WindowsApps"') do if not defined PY set "PY=%%i"
if not defined PY if exist "%LOCALAPPDATA%\Python\bin\python.exe" set "PY=%LOCALAPPDATA%\Python\bin\python.exe"
if not defined PY set "PY=py"
echo Started %date% %time% > build_log.txt
echo Using Python: %PY% >> build_log.txt
echo Using Python: %PY%
"%PY%" --version >> build_log.txt 2>&1
echo [1/3] Installing libraries...
"%PY%" -m pip install -r requirements.txt >> build_log.txt 2>&1
echo [2/3] Testing Opinet API key...
echo ==== API TEST ==== >> build_log.txt
"%PY%" -c "import requests,json;k=json.load(open('settings.json'))['api_key'];r=requests.get('http://www.opinet.co.kr/api/lowTop10.do',params=dict(code=k,out='json',prodcd='B027',area='0101',cnt=3),timeout=15);print('STATUS',r.status_code);print(r.text[:1200])" >> build_log.txt 2>&1
echo ==== IMPORT CHECK ==== >> build_log.txt
"%PY%" -c "import app; print('IMPORT OK')" >> build_log.txt 2>&1
echo [3/3] Building GasFinder.exe (takes a few minutes)...
echo ==== BUILD ==== >> build_log.txt
"%PY%" -m PyInstaller --noconfirm --onefile --windowed --name GasFinder --collect-all customtkinter --collect-all tkintermapview --collect-all pyproj app.py >> build_log.txt 2>&1
copy /y settings.json dist\ >> build_log.txt 2>&1
echo FINISHED %time% >> build_log.txt
echo.
echo ALL DONE. You can close this window and tell Claude "done".
pause
