@echo off
REM holewatch - View Logs
REM Opens the container's logs in Notepad.

setlocal
cd /d "%~dp0"

docker info >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo ERROR: Docker Desktop is not running.
    pause
    exit /b 1
)

echo Pulling latest logs to %TEMP%\holewatch.log ...
docker compose logs --tail=200 > "%TEMP%\holewatch.log" 2>&1
echo.
echo Opening in Notepad...
notepad.exe "%TEMP%\holewatch.log"
endlocal
