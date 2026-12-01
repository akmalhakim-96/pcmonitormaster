@echo off
REM Klik kanan > Run as administrator (atau klik dua kali; ia akan minta kebenaran admin)
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%~dp0install_agent.ps1\"'"
