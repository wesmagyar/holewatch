@echo off
REM holewatch - Stop
REM Stops the Docker container.

setlocal
cd /d "%~dp0"

echo.
echo ============================================
echo   holewatch - Stopping
echo ============================================
echo.

docker compose down

echo.
echo holewatch has been stopped.
echo Your data is preserved in the Docker volume.
echo Run start.bat to start it again.
echo.
pause
endlocal
