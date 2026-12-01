@echo off
REM ==== Bina pcmm_agent.exe (jalankan sekali di PC guru) ====
cd /d "%~dp0\.."
if not exist .venv-agent (
  py -3 -m venv .venv-agent || python -m venv .venv-agent
)
.venv-agent\Scripts\python -m pip install --upgrade pip
.venv-agent\Scripts\python -m pip install -r agent\requirements.txt
.venv-agent\Scripts\pyinstaller --noconfirm --onefile --noconsole --name pcmm_agent ^
  --hidden-import win32timezone --paths . agent\pcmm_agent.py
if not exist PCMM-Agent mkdir PCMM-Agent
copy /y dist\pcmm_agent.exe PCMM-Agent\
copy /y scripts\install_agent.ps1 PCMM-Agent\
copy /y scripts\uninstall_agent.ps1 PCMM-Agent\
copy /y scripts\INSTALL.bat PCMM-Agent\
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_agent_settings.ps1
echo.
echo Siap! Salin folder PCMM-Agent ke pendrive dan jalankan INSTALL.bat di setiap PC pelajar.
pause
