@echo off
rem One-click build: dist\JidanpuApp\JidanpuApp.exe (onedir mode)
rem - onedir: fast startup, lower AV false-positive rate; zip the whole folder to distribute
rem - windowed: no console window when double-clicking the exe
rem - add-data nicegui: NiceGUI static assets (page templates / frontend libs)
rem - icon: egg icon for exe / taskbar / window
rem - add-data icon.ico: browser tab favicon (read from _MEIPASS at runtime)
rem - add-data Jidanpu.py / get_img.py / auth.py: embedded crawler scripts
rem   (the app runs them via its own --crawl argument in a subprocess)
rem - collect-all webview/clr_loader/pythonnet: pywebview native window deps
rem - collect-all schedule/bs4/lxml/pyzbar + hidden config/auth: dynamic imports in crawler
rem NOTE: this file MUST stay GBK-encoded with CRLF line endings, otherwise cmd
rem       (codepage 936) mangles the Chinese comments and the build breaks.
cd /d %~dp0
rem ---- Kill any running old instance first (close button hides to tray,
rem ---- the process keeps running and locks files inside dist) ----
taskkill /F /T /IM JidanpuApp.exe >nul 2>&1
rem ---- Live data source: the copy the app actually runs from and writes to.
rem ---- dist only holds data from the last build; backing up from there would
rem ---- wipe newer files (e.g. new private-order folders) during the final /MIR.
set JDP_LIVE=D:\JidanpuApp
if not exist "%JDP_LIVE%\JidanpuApp.exe" set JDP_LIVE=%~dp0dist\JidanpuApp
echo Data source (live copy): %JDP_LIVE%
rem ---- Pre-clean dist ourselves: if something still locks files inside
rem ---- (app relaunched mid-build, antivirus scan), fail fast with a clear
rem ---- message instead of an ugly PyInstaller traceback and a broken dist.
if exist "dist\JidanpuApp" rmdir /S /Q "dist\JidanpuApp"
if exist "dist\JidanpuApp" (
  echo.
  echo [????] dist\JidanpuApp ????????????????????????????
  echo        ?????????????????��? exe?????????????????
  echo        ???��?????????D:\JidanpuApp ��???????
  pause
  exit /b 1
)
set NICEGUI_DIR=.venv\Lib\site-packages\nicegui
.venv\Scripts\python.exe -m PyInstaller --name JidanpuApp --onedir --windowed --noconfirm --clean ^
  --icon "assets\icon.ico" ^
  --version-file "assets\version.txt" ^
  --add-data "%NICEGUI_DIR%;nicegui" ^
  --add-data "assets\icon.ico;assets" ^
  --add-data "Jidanpu.py;." ^
  --add-data "get_img.py;." ^
  --add-data "auth.py;." ^
  --collect-all webview ^
  --collect-all clr_loader ^
  --collect-all pythonnet ^
  --collect-all schedule ^
  --collect-all bs4 ^
  --collect-all lxml ^
  --collect-all pyzbar ^
  --collect-all rapidocr_onnxruntime ^
  --collect-all onnxruntime ^
  --collect-all cv2 ^
  --hidden-import config ^
  --hidden-import auth ^
  --hidden-import winotify ^
  --hidden-import pystray ^
  --hidden-import pystray._win32 ^
  Jidanpu_UI.py
rem ---- Guard: never mirror a broken/partial dist over D:\JidanpuApp ----
if errorlevel 1 (
  echo.
  echo [????] PyInstaller ??????????????D:\JidanpuApp ��???????
  pause
  exit /b 1
)
if not exist "dist\JidanpuApp\JidanpuApp.exe" (
  echo.
  echo [????] ?????? dist\JidanpuApp\JidanpuApp.exe????????????????
  pause
  exit /b 1
)
rem Critical fix: .NET frozen environment needs loadFromRemoteSources enabled,
rem otherwise pywebview import clr fails and the window never shows
copy /Y "%~dp0JidanpuApp.exe.config" "%~dp0dist\JidanpuApp\JidanpuApp.exe.config" >nul
rem ---- Pull live data into the fresh build (all runtime json + images + exports).
rem ---- Copying whole *.json keeps future new data files safe automatically.
if exist "%JDP_LIVE%\*.json" copy /Y "%JDP_LIVE%\*.json" "dist\JidanpuApp\" >nul
if exist "%JDP_LIVE%\images" robocopy "%JDP_LIVE%\images" "dist\JidanpuApp\images" /E /NFL /NDL /NJH /NJS >nul
if exist "%JDP_LIVE%\exports" robocopy "%JDP_LIVE%\exports" "dist\JidanpuApp\exports" /E /NFL /NDL /NJH /NJS >nul
rem ---- ?????????????????????????�M?????????1??? ----
if exist "%JDP_LIVE%\assets\backgrounds" robocopy "%JDP_LIVE%\assets\backgrounds" "dist\JidanpuApp\assets\backgrounds" /E /NFL /NDL /NJH /NJS >nul
rem ---- Sync a runnable copy OUTSIDE D:\GetWeb ----
rem (executables launched from inside D:\GetWeb are blocked by the dev-tool
rem  sandbox from registering a tray icon; a copy elsewhere works fine).
rem dist now contains the latest data, so /MIR cannot delete anything new.
rem /XD backgrounds: /MIR ????????????? dist ??��?????????
rem ?????????????????????????��???????????????????????
robocopy "dist\JidanpuApp" "D:\JidanpuApp" /MIR /XD backgrounds /NFL /NDL /NJH /NJS >nul
if errorlevel 8 (
  echo.
  echo [????] ????? D:\JidanpuApp ????robocopy ?????? %errorlevel%???????????
  pause
  exit /b 1
)
echo Synced runnable copy to D:\JidanpuApp (use this one for tray icon)
echo.
echo Build done: dist\JidanpuApp\JidanpuApp.exe
ver >nul
pause
