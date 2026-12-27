@echo off
chcp 65001 >nul
echo 正在重启 Windows 的输入法界面（TextInputHost），它会自己再打开，不影响正在编辑的内容。
taskkill /f /im TextInputHost.exe >nul 2>&1
echo.
echo 接下来会打开 Windows 设置的「语音」页面，请把「在线语音识别」打开。
echo 打开后，用语音输入时说的话会发到微软的服务器识别。不想发送就不要打开。
start "" ms-settings:privacy-speech
echo.
echo 然后点一下记事本或微信的输入框，按 Win+H 试一句。
pause
