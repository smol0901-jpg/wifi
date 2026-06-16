import requests
import sys

token = "6706048508:AAFTvnY6Z2dxQVFWb5w0XXVKRYLBEHrXWAM"
try:
    response = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=10)
    if response.status_code == 200:
        data = response.json()
        if data['ok']:
            print(f"✅ Бот работает: @{data['result']['username']}")
            sys.exit(0)
        else:
            print("❌ Бот не отвечает")
            sys.exit(1)
    else:
        print(f"❌ Ошибка: {response.status_code}")
        sys.exit(1)
except Exception as e:
    print(f"❌ Ошибка подключения: {e}")
    sys.exit(1)
