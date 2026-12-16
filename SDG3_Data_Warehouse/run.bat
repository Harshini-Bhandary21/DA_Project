@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 goto use_python

py -3 datawarehouse\load_warehouse.py
if errorlevel 1 goto failed
start "" "http://127.0.0.1:8765"
py -3 dashboard.py
goto finished

:use_python
python datawarehouse\load_warehouse.py
if errorlevel 1 goto failed
start "" "http://127.0.0.1:8765"
python dashboard.py
goto finished

:failed
echo.
echo Warehouse load failed. Check the error above.
pause
exit /b 1

:finished
echo.
echo Dashboard stopped.
pause
