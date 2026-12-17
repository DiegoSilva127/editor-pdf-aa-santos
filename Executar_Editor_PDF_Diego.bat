@echo off
setlocal
set "EXE=%~dp0dist\Editor de PDF do Diego\Editor de PDF do Diego.exe"
if exist "%EXE%" (
    start "" "%EXE%" %*
) else (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app_main.py" %*
)
