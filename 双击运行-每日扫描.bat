@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 右侧波段交易系统

rem ---------- 找 Python ----------
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

rem ---------- 第一次运行：自动安装 ----------
if exist ".venv\installed.ok" goto run
echo.
echo 第一次运行，正在自动安装所需组件，大约需要 2-5 分钟，请稍候...
echo.
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto fail
echo ok> ".venv\installed.ok"
echo.
echo 安装完成！
echo.

:run
echo 正在下载最新行情并扫描明日买点（要改市场、资金、代码，用记事本打开 run_daily.py 修改顶部设置）...
echo.
".venv\Scripts\python.exe" run_daily.py
echo.
pause
exit /b 0

:nopython
echo.
echo 没有找到 Python。即将打开 Python 下载页面。
echo 安装时请务必勾选底部的 "Add python.exe to PATH"，装好后再双击本文件。
echo.
start "" "https://www.python.org/downloads/"
pause
exit /b 1

:fail
echo.
echo 安装失败。请检查网络后再双击一次；仍然失败的话，把这个窗口截图发给 Claude。
echo.
pause
exit /b 1
