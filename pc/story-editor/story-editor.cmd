@echo off
rem Starts the Twin Horizons story editor. Needs Python 3.10 or newer; every argument goes to start.py.
rem The game folder: --game <folder>, or the TH_GAME environment variable, or it asks once.
setlocal
set "HERE=%~dp0"
set "PYEXE="
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PYEXE=py -3"
)
if not defined PYEXE (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
  )
)
if not defined PYEXE (
  echo Python 3.10 or newer was not found.
  where winget >nul 2>nul
  if errorlevel 1 (
    echo Install it from https://www.python.org/downloads/ and run this file again.
    pause
    exit /b 1
  )
  set /p ANSWER=Install Python 3.12 with winget now? [y/N]:
  if /i not "%ANSWER%"=="y" (
    echo Install Python 3.10 or newer, then run this file again.
    pause
    exit /b 1
  )
  winget install --id Python.Python.3.12 -e --source winget
  echo Python is installed. Close this window and run this file again.
  pause
  exit /b 1
)
%PYEXE% "%HERE%start.py" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
