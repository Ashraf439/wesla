@echo off
cd /d "%~dp0"
set "HF_HOME=%CD%\.venv\huggingface"
set "HF_HUB_DISABLE_SYMLINKS=1"
set "GRADIO_ANALYTICS_ENABLED=False"
set "GRADIO_SERVER_NAME=127.0.0.1"
set "PYTHONUTF8=1"
rem From a terminal (VS Code, PowerShell, cmd): WESLA runs there and shows its log; Ctrl+C stops it.
rem Double-clicked: WESLA moves to the background with no window; Quit Wesla in its sidebar stops it.
rem Either way the full log is in data\logs\wesla.log.
".venv\Scripts\python.exe" -m wesla --hide-own-window ui
