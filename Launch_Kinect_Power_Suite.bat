@echo off
title Xbox One Kinect v2 Studio GUI
cd /d "%~dp0"
start "KinectStudio" ".venv\Scripts\python.exe" "kinect_studio_gui.py"
