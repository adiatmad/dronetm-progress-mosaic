@echo off
rem Launchers installed before the browser version was removed refuse any update without this file. Keep it.
start "" "%SystemRoot%\System32\wscript.exe" "%~dp0launch_latest.vbs"
