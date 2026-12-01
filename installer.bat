@echo off
chcp 65001 >nul
echo === Installation de Zephyr (by Windy Project) ===
py -m pip install --upgrade pip
py -m pip install pyautogui customtkinter opencv-python pillow pynput pyperclip pytesseract anthropic google-genai
echo.
echo (Optionnel, dictee vocale) : py -m pip install SpeechRecognition pyaudio
echo.
echo Pour le clic sur du texte (OCR), installe aussi Tesseract-OCR :
echo   https://github.com/UB-Mannheim/tesseract/wiki  (coche la langue "French")
echo.
echo Pour ton logo : copie logo_sans_ffont.png dans le dossier assets\ sous le nom logo.png
pause
