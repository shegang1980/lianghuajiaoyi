@echo off
chcp 65001 >nul
title 蓝牙鼠标诊断
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0bluetooth-check.ps1"
