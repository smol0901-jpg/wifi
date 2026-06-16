import os
import subprocess
import time
import socket

def has_internet():
    try:
        socket.create_connection(("8.8.8.8", 53), timeout=3)
        return True
    except:
        return False

def get_current_wifi():
    result = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, encoding='cp866')
    for line in result.stdout.split('\n'):
        if 'SSID' in line and ':' in line:
            return line.split(':')[-1].strip()
    return None

def connect_to_wifi(ssid):
    subprocess.run(f'netsh wlan connect name="{ssid}"', shell=True)
    time.sleep(3)
    return get_current_wifi() == ssid

print("Network Watcher V1.0 - Базовый мониторинг")
print("="*50)

while True:
    current = get_current_wifi()
    internet = has_internet()
    
    if internet:
        print(f"[{time.strftime('%H:%M:%S')}] ✅ Интернет есть - {current}")
    else:
        print(f"[{time.strftime('%H:%M:%S')}] ❌ НЕТ ИНТЕРНЕТА - {current}")
    
    time.sleep(30)
