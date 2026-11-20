@echo off
rem Starts the RakshaGrid hub on http://127.0.0.1:8000  (Ctrl+C to stop).
rem The hub never needs the internet; the map is read from data\maps\india.pmtiles.
cd /d "%~dp0..\backend"
start "" http://127.0.0.1:8000/
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
