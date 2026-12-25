@echo off
rem Double-click to start Streetcar vs. Human. Sets itself up on the first run.
setlocal
cd /d "%~dp0"

rem Packages and the TTC database live here, so OneDrive does not sync them.
set "STREETCAR_HOME=%LOCALAPPDATA%\streetcar-vs-human"
set "VENV=%STREETCAR_HOME%\venv"

set "PY="
if not exist "%USERPROFILE%\anaconda3\python.exe" goto trypy
set "PY=%USERPROFILE%\anaconda3\python.exe"
set "PATH=%USERPROFILE%\anaconda3;%USERPROFILE%\anaconda3\Library\bin;%USERPROFILE%\anaconda3\Scripts;%PATH%"
goto found
:trypy
py -3 --version >nul 2>&1 && set "PY=py" && goto found
python --version >nul 2>&1 && set "PY=python" && goto found
echo Python was not found. Install it from https://www.python.org/downloads/
goto failed

:found
"%PY%" -c "import sys; sys.exit(sys.version_info < (3, 10))"
if errorlevel 1 echo This needs Python 3.10 or newer.& goto failed
if exist "%VENV%\ready.txt" goto start
echo Setting up. This happens once and takes a minute...
"%PY%" -m venv "%VENV%"
if errorlevel 1 goto failed
"%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo ok> "%VENV%\ready.txt"

:start
"%VENV%\Scripts\python.exe" app.py %*
if errorlevel 1 goto failed
goto :eof

:failed
echo.
echo Something went wrong. The message above says what.
pause
exit /b 1
