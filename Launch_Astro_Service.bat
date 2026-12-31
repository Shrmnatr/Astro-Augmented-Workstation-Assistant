@echo off
cd /d "%~dp0"
start "" ".\.venv\Scripts\pythonw.exe" -m astro_service.server
