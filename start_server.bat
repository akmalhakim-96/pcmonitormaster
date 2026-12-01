@echo off
REM ==== PC Monitor Master - mulakan server di PC guru ====
cd /d "%~dp0"
if not exist .venv (
  echo Menyediakan Python buat kali pertama...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r server\requirements.txt
)
.venv\Scripts\python -m server --port 8000
pause
