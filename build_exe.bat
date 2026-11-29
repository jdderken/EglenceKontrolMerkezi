@echo off
title SelfControl Stage Suite - EXE Paketleyici
echo Serebral ve multimedya paketler kuruluyor...
pip install pyinstaller yt-dlp pillow

echo icon.png -> icon.ico donusumu yapiliyor...
python -c "from PIL import Image; img = Image.open('icon.png'); img.save('icon.ico', format='ICO', sizes=[(256, 256), (128, 128), (64, 64), (32, 32), (16, 16)])"

echo Eski derleme dosyalari temizleniyor...
if exist build rmdir /S /Q build
if exist dist rmdir /S /Q dist

echo SelfControl.exe derleniyor, lutfen bekleyin...
pyinstaller --noconfirm --onedir --windowed --name "SelfControl" --icon="icon.ico" --hidden-import=yt_dlp main.py

echo Arayuz, simgeler ve medya klasorleri EXE yanina kopyalaniyor...
copy /Y control_ui.html dist\SelfControl\
copy /Y bingo_stage.html dist\SelfControl\
copy /Y icon.png dist\SelfControl\
if exist assets xcopy /E /Y /I assets dist\SelfControl\assets\

echo.
echo ====================================================
echo TAMAMLANDI! Isletim programiniz: dist\SelfControl\SelfControl.exe
echo ====================================================
pause