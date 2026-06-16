import threading
import time
import requests
import json

class TelegramBot:
    def __init__(self, token, chat_id):
        self.token = token
        self.chat_id = chat_id
        self.running = True
        self.last_update = 0
        self.start_listener()
    
    def send_message(self, text):
        try:
            url = f"https://api.telegram.org/bot{self.token}/sendMessage"
            requests.post(url, json={"chat_id": self.chat_id, "text": text}, timeout=5)
        except:
            pass
    
    def get_updates(self):
        try:
            url = f"https://api.telegram.org/bot{self.token}/getUpdates"
            response = requests.get(url, params={"offset": self.last_update + 1, "timeout": 30}, timeout=35)
            if response.status_code == 200:
                data = response.json()
                if data.get('ok'):
                    for update in data.get('result', []):
                        self.last_update = update['update_id']
                        message = update.get('message', {})
                        text = message.get('text', '')
                        if text:
                            self.process_command(text)
        except:
            pass
    
    def process_command(self, command):
        from network_watcher_light import NetworkManager
        nm = NetworkManager(None)
        
        if command == '/wifi':
            self.send_message(f"🌐 Текущая сеть: {nm.get_current_wifi() or 'Нет'}")
        elif command == '/signal':
            self.send_message(f"📶 Сигнал: {nm.get_signal_quality()}%")
        elif command == '/ping':
            self.send_message(f"⏱ Пинг: {nm.get_ping()} мс")
        elif command == '/status':
            status = f"""📡 СТАТУС NEURAL_ARCHITECT
🌐 Сеть: {nm.get_current_wifi() or 'Нет'}
📶 Сигнал: {nm.get_signal_quality()}%
🌍 Интернет: {'✅ Да' if nm.has_internet() else '❌ Нет'}
⏱ Пинг: {nm.get_ping()} мс"""
            self.send_message(status)
        elif command == '/stop':
            self.send_message("⏸️ Программа приостановлена")
        elif command == '/start':
            self.send_message("✅ Программа возобновлена")
    
    def start_listener(self):
        def listen():
            while self.running:
                self.get_updates()
                time.sleep(1)
        threading.Thread(target=listen, daemon=True).start()
        print("✅ TelegramBot запущен")
    
    def stop(self):
        self.running = False

if __name__ == "__main__":
    print("Модуль готов")
