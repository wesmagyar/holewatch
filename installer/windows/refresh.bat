@echo off
REM holewatch - Refresh
REM Pulls fresh data from ESI and zKill right now.

setlocal
cd /d "%~dp0"

echo.
echo ============================================
echo   holewatch - Refreshing data
echo ============================================
echo.

docker info >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo ERROR: Docker Desktop is not running.
    pause
    exit /b 1
)

docker compose up -d >nul 2>&1

echo Pulling character data from ESI...
docker exec holewatch holewatch collect
echo.
echo Pulling WH killmail data from zKill...
docker exec holewatch holewatch watch --min-interval 0
echo.
echo Re-rendering dashboard...
docker exec holewatch holewatch dashboard
echo.
echo Done! Refresh your browser to see the new data.
echo.
pause
endlocal
