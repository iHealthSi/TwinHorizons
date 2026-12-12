@echo off
rem Builds pc\toolset\out\TwinHorizons-Toolset.exe (one file; needs the .NET 10 SDK to build, the .NET 10 Desktop
rem Runtime and the WebView2 runtime to run). Flag: build.cmd --out <folder>   (default: out next to this file)
setlocal
cd /d "%~dp0"
set "OUT=%~dp0out"
if /i "%~1"=="--out" set "OUT=%~2"
dotnet publish "Toolset.csproj" -c Release -r win-x64 --self-contained false -p:PublishSingleFile=true -o "%OUT%" --nologo
if errorlevel 1 (
  echo.
  echo The build failed ^(see above^).
  pause
  exit /b 1
)
echo.
echo Built: %OUT%\TwinHorizons-Toolset.exe
