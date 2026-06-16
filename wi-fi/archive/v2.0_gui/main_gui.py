import os
import sys
import subprocess
import re
import time
import requests
import sqlite3
import json
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox
from datetime import datetime
import logging
from logging.handlers import RotatingFileHandler

# ========== НАСТРОЙКИ ==========
TELEGRAM_BOT_TOKEN = "6706048508:AAFTvnY6Z2dxQVFWb5w0XXVKRYLBEHrXWAM"
TELEGRAM_CHAT_ID = "-1003809082245"
LOG_DIR = os.path.join(os.path.dirname(__file__), "logs")
DB_PATH = os.path.join(os.path.dirname(__file__), "wifi_networks.db")
QUEUE_FILE = os.path.join(os.path.dirname(__file__), "message_queue.json")

# ОПТИМИЗИРОВАННЫЕ интервалы (реже проверяем)
INTERVALS = [3, 10, 20, 30, 60, 120, 300, 600, 900]  # 3с,10с,20с,30с,1м,2м,5м,10м,15м
INTERVAL_NAMES = ["3 сек", "10 сек", "20 сек", "30 сек", "1 мин", "2 мин", "5 мин", "10 мин", "15 мин"]
STABLE_TIME_REQUIRED = 180
# ================================

os.makedirs(LOG_DIR, exist_ok=True)
log_file = os.path.join(LOG_DIR, "network_watcher.log")
logger = logging.getLogger("NetworkWatcher")
logger.setLevel(logging.INFO)
file_handler = RotatingFileHandler(log_file, maxBytes=10*1024*1024, backupCount=2, encoding='utf-8')
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(file_handler)

class MessageQueue:
    def __init__(self, queue_file):
        self.queue_file = queue_file
        self.queue = []
        self.lock = threading.Lock()
        self.load_queue()
    
    def load_queue(self):
        try:
            if os.path.exists(self.queue_file):
                with open(self.queue_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.queue = data.get('messages', [])
        except:
            pass
    
    def save_queue(self):
        try:
            with open(self.queue_file, 'w', encoding='utf-8') as f:
                json.dump({'messages': self.queue}, f, ensure_ascii=False, indent=2)
        except:
            pass
    
    def add_message(self, message):
        with self.lock:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.queue.append(f"[{timestamp}]\n{message}")
            if len(self.queue) > 50:
                self.queue.pop(0)
            self.save_queue()
    
    def get_all_messages(self):
        with self.lock:
            return self.queue.copy()
    
    def clear(self):
        with self.lock:
            self.queue.clear()
            self.save_queue()

class WiFiDatabase:
    def __init__(self, db_path):
        self.db_path = db_path
        self.init_database()
        self.cache = None
        self.cache_time = 0
    
    def init_database(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS wifi_networks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ssid TEXT UNIQUE NOT NULL,
                priority INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                is_enabled INTEGER DEFAULT 1
            )
        ''')
        conn.commit()
        conn.close()
    
    def get_all_networks(self, use_cache=True):
        # Кешируем на 30 секунд
        if use_cache and self.cache and (time.time() - self.cache_time) < 30:
            return self.cache
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT ssid, priority, success_count FROM wifi_networks WHERE is_enabled = 1 ORDER BY priority DESC')
        self.cache = cursor.fetchall()
        self.cache_time = time.time()
        conn.close()
        return self.cache

class NetworkMonitorGUI:
    def __init__(self):
        self.db = WiFiDatabase(DB_PATH)
        self.msg_queue = MessageQueue(QUEUE_FILE)
        self.running = True
        self.monitoring = True
        self.current_interval_index = 0
        self.stable_start_time = None
        self.last_status = None
        self.last_network = None
        self.switch_count = 0
        self.last_sync_time = 0
        self.cached_current_wifi = None
        self.cached_internet = None
        self.cache_time = 0
        
        # Создаём окно
        self.root = tk.Tk()
        self.root.title("Network Watcher")
        self.root.geometry("500x600")
        
        # Отключаем лишние события
        self.root.tk.call('tk', 'scaling', 1.0)
        
        self.create_widgets()
        
        # Запускаем мониторинг
        self.start_monitoring()
        
        # Запускаем обновление UI (реже)
        self.update_ui()
        
        # Запускаем обработку очереди
        self.process_queue_thread = threading.Thread(target=self.process_queue_loop, daemon=True)
        self.process_queue_thread.start()
    
    def create_widgets(self):
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Заголовок
        title_label = ttk.Label(main_frame, text="🌐 Network Watcher", font=('Arial', 14, 'bold'))
        title_label.pack(pady=(0, 10))
        
        # Статус (упрощённый)
        status_frame = ttk.LabelFrame(main_frame, text="Статус", padding="8")
        status_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.status_label = ttk.Label(status_frame, text="Статус: Проверка...", font=('Arial', 10))
        self.status_label.pack(anchor=tk.W)
        
        self.network_label = ttk.Label(status_frame, text="Сеть: --", font=('Arial', 9))
        self.network_label.pack(anchor=tk.W)
        
        self.interval_label = ttk.Label(status_frame, text="Интервал: --", font=('Arial', 9))
        self.interval_label.pack(anchor=tk.W)
        
        # Список сетей (упрощённый)
        networks_frame = ttk.LabelFrame(main_frame, text="Wi-Fi сети", padding="8")
        networks_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        
        columns = ("ssid", "priority")
        self.networks_tree = ttk.Treeview(networks_frame, columns=columns, show="headings", height=5)
        self.networks_tree.heading("ssid", text="SSID")
        self.networks_tree.heading("priority", text="Приор")
        self.networks_tree.column("ssid", width=250)
        self.networks_tree.column("priority", width=50)
        self.networks_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        scrollbar = ttk.Scrollbar(networks_frame, orient=tk.VERTICAL, command=self.networks_tree.yview)
        self.networks_tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # Кнопки
        btn_frame = ttk.Frame(main_frame)
        btn_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.start_stop_btn = ttk.Button(btn_frame, text="⏸ Пауза", command=self.toggle_monitoring, width=10)
        self.start_stop_btn.pack(side=tk.LEFT, padx=2)
        
        ttk.Button(btn_frame, text="📤 Отправить", command=self.flush_queue, width=10).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="➕ Добавить", command=self.add_network, width=10).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn_frame, text="❌ Выход", command=self.quit_app, width=10).pack(side=tk.RIGHT, padx=2)
        
        # Лог (очищаем старые сообщения)
        log_frame = ttk.LabelFrame(main_frame, text="Лог", padding="8")
        log_frame.pack(fill=tk.BOTH, expand=True)
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=8, font=('Consolas', 8))
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        # Ограничиваем размер лога
        self.log_text.bind('<<Modified>>', self.limit_log)
    
    def limit_log(self, event=None):
        """Ограничиваем лог 200 строками"""
        if self.log_text.get('1.0', tk.END).count('\n') > 200:
            self.log_text.delete('1.0', '100.0')
        self.log_text.edit_modified(False)
    
    def add_log(self, message, level="INFO"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n")
        self.log_text.see(tk.END)
        logger.info(message)
    
    def run_cmd(self, command):
        """Быстрое выполнение команд"""
        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding='cp866', timeout=5)
            return result.stdout
        except:
            return ""
    
    def get_windows_networks_fast(self):
        """Быстрое получение сетей (кэшируем)"""
        if hasattr(self, '_cached_networks') and (time.time() - self._cached_networks_time) < 60:
            return self._cached_networks
        
        output = self.run_cmd(["netsh", "wlan", "show", "profiles"])
        networks = []
        for line in output.split('\n'):
            if ':' in line and ('Все профили пользователей' in line or 'All User Profile' in line):
                ssid = line.split(':')[-1].strip()
                if ssid and len(ssid) > 0 and ssid not in networks:
                    networks.append(ssid)
        
        self._cached_networks = networks
        self._cached_networks_time = time.time()
        return networks
    
    def get_current_wifi_fast(self):
        """Быстрое получение текущей сети (кэшируем на 2 секунды)"""
        now = time.time()
        if self.cached_current_wifi and (now - self.cache_time) < 2:
            return self.cached_current_wifi
        
        output = self.run_cmd(["netsh", "wlan", "show", "interfaces"])
        for line in output.split('\n'):
            if 'SSID' in line and ':' in line:
                ssid = line.split(':')[-1].strip()
                if ssid:
                    self.cached_current_wifi = ssid
                    self.cache_time = now
                    return ssid
        return None
    
    def has_internet_fast(self):
        """Быстрая проверка интернета (кэшируем на 2 секунды)"""
        now = time.time()
        if self.cached_internet is not None and (now - self.cache_time) < 2:
            return self.cached_internet
        
        try:
            requests.get("https://www.google.com", timeout=2)
            self.cached_internet = True
            return True
        except:
            self.cached_internet = False
            return False
    
    def connect_to_wifi(self, ssid):
        try:
            subprocess.run(f'netsh wlan connect name="{ssid}"', shell=True, capture_output=True, timeout=5)
            time.sleep(2)
            return self.get_current_wifi_fast() == ssid
        except:
            return False
    
    def try_all_networks(self):
        networks = self.db.get_all_networks()
        current = self.get_current_wifi_fast()
        
        for net in networks:
            ssid, priority, success = net
            if ssid == current:
                continue
            
            self.add_log(f"Пробую: {ssid}")
            
            if self.connect_to_wifi(ssid):
                time.sleep(1)
                if self.has_internet_fast():
                    self.add_log(f"✅ Подключен к {ssid}!", "SUCCESS")
                    self.msg_queue.add_message(
                        f"🔄 ПЕРЕКЛЮЧЕНИЕ\n"
                        f"Было: {current or 'Нет'}\n"
                        f"Стало: {ssid}"
                    )
                    self.switch_count += 1
                    return True
        return False
    
    def monitor_loop(self):
        """Основной цикл мониторинга (оптимизированный)"""
        while self.monitoring:
            try:
                # Синхронизация раз в 10 минут
                now = time.time()
                if now - self.last_sync_time > 600:
                    windows_nets = self.get_windows_networks_fast()
                    conn = sqlite3.connect(DB_PATH)
                    cursor = conn.cursor()
                    for ssid in windows_nets:
                        cursor.execute('INSERT OR IGNORE INTO wifi_networks (ssid) VALUES (?)', (ssid,))
                    conn.commit()
                    conn.close()
                    self.last_sync_time = now
                
                current = self.get_current_wifi_fast()
                internet = self.has_internet_fast()
                
                if internet:
                    if self.last_status != "OK":
                        self.add_log(f"✅ Интернет есть: {current}", "SUCCESS")
                        self.last_status = "OK"
                        self.stable_start_time = now
                        self.flush_queue()
                    
                    if self.stable_start_time:
                        stable = now - self.stable_start_time
                        if stable >= STABLE_TIME_REQUIRED and self.current_interval_index < len(INTERVALS)-1:
                            self.current_interval_index += 1
                            self.stable_start_time = now
                            if self.current_interval_index > 2:  # После 30 сек не пишем в лог
                                pass
                else:
                    if self.last_status != "ERROR":
                        self.add_log(f"⚠️ НЕТ ИНТЕРНЕТА! Сеть: {current}", "WARNING")
                        self.last_status = "ERROR"
                        self.current_interval_index = 0
                        self.stable_start_time = None
                        
                        if self.try_all_networks():
                            self.stable_start_time = time.time()
                            self.add_log("✅ Сеть переключена", "SUCCESS")
                            self.last_status = "OK"
                
                time.sleep(INTERVALS[self.current_interval_index])
                
            except Exception as e:
                self.add_log(f"Ошибка: {e}", "ERROR")
                time.sleep(10)
    
    def flush_queue(self):
        messages = self.msg_queue.get_all_messages()
        if not messages:
            return
        
        combined = "📦 СОБЫТИЯ\n" + "\n---\n".join(messages[-5:])
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
            requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": combined[:4000]}, timeout=5)
            self.msg_queue.clear()
            self.add_log(f"Отправлено {len(messages)} сообщений", "SUCCESS")
        except:
            pass
    
    def process_queue_loop(self):
        while self.monitoring:
            time.sleep(30)
            if self.has_internet_fast() and len(self.msg_queue.get_all_messages()) > 0:
                self.flush_queue()
    
    def add_network(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("Добавить сеть")
        dialog.geometry("280x120")
        
        ttk.Label(dialog, text="SSID:").pack(pady=(10, 0))
        ssid_entry = ttk.Entry(dialog, width=30)
        ssid_entry.pack(pady=5)
        
        ttk.Label(dialog, text="Приоритет:").pack()
        priority_entry = ttk.Entry(dialog, width=10)
        priority_entry.insert(0, "0")
        priority_entry.pack(pady=5)
        
        def save():
            ssid = ssid_entry.get().strip()
            priority = int(priority_entry.get() or "0")
            if ssid:
                conn = sqlite3.connect(DB_PATH)
                cursor = conn.cursor()
                cursor.execute('INSERT OR REPLACE INTO wifi_networks (ssid, priority, success_count) VALUES (?, ?, ?)',
                              (ssid, priority, 0))
                conn.commit()
                conn.close()
                self.add_log(f"➕ Добавлена: {ssid} (приор:{priority})", "SUCCESS")
                dialog.destroy()
        
        ttk.Button(dialog, text="Добавить", command=save).pack(pady=10)
    
    def update_ui(self):
        """Обновление UI (раз в 2 секунды)"""
        if self.monitoring:
            current = self.get_current_wifi_fast()
            internet = self.has_internet_fast()
            status = "🟢 Интернет есть" if internet else "🔴 НЕТ ИНТЕРНЕТА"
            self.status_label.config(text=f"{status}")
            self.network_label.config(text=f"Сеть: {current or 'Нет'}")
            self.interval_label.config(text=f"Интервал: {INTERVAL_NAMES[self.current_interval_index]}")
            
            # Обновляем список сетей (раз в 10 секунд)
            if int(time.time()) % 10 == 0:
                for item in self.networks_tree.get_children():
                    self.networks_tree.delete(item)
                for net in self.db.get_all_networks():
                    self.networks_tree.insert("", tk.END, values=(net[0], net[1]))
        
        self.root.after(2000, self.update_ui)
    
    def start_monitoring(self):
        self.monitor_thread = threading.Thread(target=self.monitor_loop, daemon=True)
        self.monitor_thread.start()
        self.add_log("🟢 Мониторинг запущен")
    
    def toggle_monitoring(self):
        self.monitoring = not self.monitoring
        if self.monitoring:
            self.start_stop_btn.config(text="⏸ Пауза")
            self.start_monitoring()
            self.add_log("▶️ Возобновлён")
        else:
            self.start_stop_btn.config(text="▶️ Старт")
            self.add_log("⏸️ Пауза")
    
    def quit_app(self):
        if messagebox.askyesno("Выход", "Закрыть программу?"):
            self.monitoring = False
            self.root.quit()
            self.root.destroy()
            os._exit(0)
    
    def run(self):
        self.root.mainloop()

if __name__ == "__main__":
    app = NetworkMonitorGUI()
    app.run()
