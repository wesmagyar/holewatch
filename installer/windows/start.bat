@echo off
REM holewatch - Start
REM Brings up the Docker container and opens the dashboard in your browser.

setlocal

cd /d "%~dp0"

echo.
echo ============================================
echo   holewatch - Starting
echo ============================================
echo.

REM Check if Docker is running
docker info >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo ERROR: Docker Desktop is not running.
    echo.
    echo Please start Docker Desktop, wait for it to say "Docker Desktop is running"
    echo in the system tray, then run this script again.
    echo.
    pause
    exit /b 1
)

REM Start the container (idempotent — no-op if already running)
echo Starting holewatch container...
docker compose up -d
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo ERROR: Failed to start the container.
    echo.
    echo Try running "view-logs.bat" to see what went wrong, or run
    echo "refresh.bat" to try again.
    echo.
    pause
    exit /b 1
)

REM Wait for the dashboard to be ready
echo Waiting for the dashboard to come up...
set /a TRIES=0
:WAIT_LOOP
set /a TRIES+=1
if %TRIES% GTR 30 (
    echo.
    echo WARNING: Dashboard didn't respond after 30 seconds.
    echo The container is running but may still be initializing.
    echo Try opening http://127.0.0.1:8765/ in your browser.
    goto OPEN_BROWSER
)
powershell -Command "try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 http://127.0.0.1:8765/ -ErrorAction Stop).StatusCode } catch { 0 }" >nul 2>&1
if %ERRORLEVEL% EQU 0 goto OPEN_BROWSER
timeout /t 1 /nobreak >nul
goto WAIT_LOOP

:OPEN_BROWSER
echo.
echo Dashboard is up at http://127.0.0.1:8765/
echo Opening in your browser...
start "" http://127.0.0.1:8765/
echo.
echo You can close this window. The container will keep running in the background.
echo To stop it later, run stop.bat
endlocal
