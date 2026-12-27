@echo off
setlocal
cd /d "%~dp0"
"%APPDATA%\npm\claude.cmd" --model sonnet %*
