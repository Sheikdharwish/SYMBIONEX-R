@echo off
setlocal
cd /d "%~dp0"
echo Starting SYMBIONEX-R Spatial Intelligence Studio on http://127.0.0.1:8766/ ...
start "" "http://127.0.0.1:8766/"
python web_app.py --host 127.0.0.1 --port 8766 %*
