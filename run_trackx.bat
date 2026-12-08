@echo off
cd /d "%~dp0"
echo Starting TrackX Smart Vehicle Monitoring System...
where uv >nul 2>nul
if %errorlevel%==0 (
    uv sync
    uv run python app.py
    goto :eof
)
where python >nul 2>nul
if %errorlevel%==0 (
    if not exist ".venv\Scripts\python.exe" (
        python -m venv .venv
        .venv\Scripts\pip install -r requirements.txt
    )
    .venv\Scripts\python app.py
    goto :eof
)
echo Python or uv was not found on PATH. Please install Python 3.11+ or uv.
pause
