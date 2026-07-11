holewatch
===========

A personal EVE Online tracker. Pulls your character data and
wormhole killmails, renders a dashboard in your browser.


GETTING STARTED
---------------

1. Make sure Docker Desktop is installed and running.
   - Get it from https://www.docker.com/products/docker-desktop/
   - Look for the whale icon in your system tray. When it says
     "Docker Desktop is running", you're good.

2. Double-click "holewatch" in the Start Menu (or the desktop
   shortcut). This starts the container and opens your browser to
   the dashboard.

3. The first time you run it, you'll see a setup wizard for EVE
   SSO. Follow the prompts to enter your EVE SSO client_id and
   authorize the app.

4. After setup, the dashboard opens automatically. To see fresh
   data, click "Refresh Now" in the Start Menu.


WHAT'S IN THE START MENU
------------------------

  holewatch     Opens the dashboard in your browser
  Open Dashboard  Same as above
  Refresh Now     Pulls fresh data right now
  View Logs       Opens the container's log file
  Uninstall       Removes holewatch


WHERE'S MY DATA
---------------

Your character data, dashboard, and logs are in a Docker volume
called "holewatch-data". To find it:

  docker volume inspect holewatch-data

To back it up:

  docker run --rm -v holewatch-data:/data -v %USERPROFILE%\Desktop:/backup ^
    alpine tar czf /backup/holewatch-backup.tar.gz -C /data .

To restore from a backup, use the same command in reverse (untar
into the volume).


TROUBLESHOOTING
---------------

"Docker Desktop is not running"
  Start Docker Desktop from the Start Menu and wait for the whale
  icon in the system tray to say "Docker Desktop is running".

"Container fails to start"
  Run "View Logs" from the Start Menu to see what went wrong.

"Port 8765 is already in use"
  Another service is using port 8765. Either stop that service, or
  edit docker-compose.yml in the install directory and change the
  ports line to "9999:8765" (or any free port).

"Windows protected your PC" when running the installer
  SmartScreen blocks unsigned .exe files. Click "More info" then
  "Run anyway". The installer is safe — it just isn't code-signed.


MORE INFO
---------

  Documentation:  https://github.com/wesmagyar/holewatch
  Issues:         https://github.com/wesmagyar/holewatch/issues
