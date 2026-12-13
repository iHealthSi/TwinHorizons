@echo off
rem Twin Horizons Live2D viewer launcher. No arguments: serve --open. Else the arguments go to l2d_viewer.py.
rem Set TH_GAME to the game folder, or pass --game DIR.
setlocal
set "PYX="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PYX=py -3"
if not defined PYX (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PYX=python"
)
if not defined PYX (
  echo Python 3.10 or newer was not found. Install it from https://www.python.org/ and run this file again.
  exit /b 1
)
if "%~1"=="" (
  %PYX% "%~dp0l2d_viewer.py" serve --open
) else (
  %PYX% "%~dp0l2d_viewer.py" %*
)
exit /b %errorlevel%
