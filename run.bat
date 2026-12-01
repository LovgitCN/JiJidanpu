@echo off
rem Run the app from source - NO packaging needed.
rem Edit code, then just run this (or restart the app if it is already open).
rem Data is shared with the packaged copy in D:\JidanpuApp (one dataset for both).
cd /d %~dp0
set JDP_DATA_DIR=D:\JidanpuApp
start "" ".venv\Scripts\pythonw.exe" src\Jidanpu_UI.py
