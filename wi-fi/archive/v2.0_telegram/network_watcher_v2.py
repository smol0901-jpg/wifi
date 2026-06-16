import os
import subprocess
import time
import requests
import socket

TELEGRAM_TOKEN = "6706048508:AAFTvnY6Z2dxQVFWb5w0XXVKRYLBEHrXWAM"
TELEGRAM_CHAT_ID = "-1003809082245"

def send_telegram(message):
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message}, timeout=5)
    except:
        pass

def has_internet():
    try:
        requests.get("https://www.google.com", timeout=3)
        return True
    except:
        return False

def get_current_wifi():
    result = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, encoding='cp866')
    for line in result.stdout.split('\n'):
        if 'SSID' in line and ':' in line:
            return line.split(':')[-1].strip()
    return None

print("Network Watcher V2.0 - С Telegram ботом")
print("="*50)

while True:
    internet = has_internet()
    current = get_current_wifi()
    
    if not internet:
        send_telegram(f"⚠️ НЕТ ИНТЕРНЕТА! Сеть: {current}")
        print(f"[{time.strftime('%H:%M:%S')}] ❌ НЕТ ИНТЕРНЕТА - уведомление отправлено")
    
    time.sleep(60)
