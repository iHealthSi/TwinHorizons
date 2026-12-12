@echo off
rem Twin Horizons save manager: finds Python 3.10+ and starts save_gui.py. Extra arguments are passed on.
rem Set TH_GAME to your game folder to give the names map (extra\pc\names.json).
setlocal
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python 3.10 or newer was not found. Install it from python.org and run this again.
  pause
  exit /b 1
)
%PY% -I "%~dp0save_gui.py" %*
if errorlevel 1 pause
