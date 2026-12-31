@echo off
setlocal
pushd "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "src\ui\start.py"
) else (
    python "src\ui\start.py"
)
set "status=%errorlevel%"
popd
if not "%status%"=="0" pause
exit /b %status%
