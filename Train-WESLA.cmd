@echo off
rem Trains WESLA's adapters on this computer's NVIDIA GPU, then imports the result.
rem The first run sets up .venv-train (about 3 GB) and checks the GPU; later runs start at once.
rem Options: --dry-run (plan only)  --setup-only  --reinstall (after a driver update)  --cpu
cd /d "%~dp0"
set "HF_HOME=%CD%\.venv\huggingface"
set "HF_HUB_DISABLE_SYMLINKS=1"
set "PYTHONUTF8=1"
".venv\Scripts\python.exe" -m wesla train %*
