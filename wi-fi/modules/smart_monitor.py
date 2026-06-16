import sqlite3
import time
import threading
from datetime import datetime

class SmartMonitor:
    def __init__(self, db_path):
        self.db_path = db_path
        self.init_db()
        self.running = True
        self.start_background_monitoring()
    
    def init_db(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS quality_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                signal_quality INTEGER,
                ping_ms INTEGER,
                packet_loss REAL,
                score INTEGER,
                status TEXT
            )
        ''')
        conn.commit()
        conn.close()
    
    def calculate_score(self, signal, ping, packet_loss):
        score = 100
        if signal < 30: score -= 40
        elif signal < 50: score -= 20
        elif signal < 70: score -= 10
        if ping > 200: score -= 30
        elif ping > 100: score -= 15
        elif ping > 50: score -= 5
        score -= packet_loss * 2
        return max(0, min(100, score))
    
    def get_status(self, score):
        if score >= 80: return "🟢 Отлично"
        if score >= 60: return "🟡 Хорошо"
        if score >= 40: return "🟠 Средне"
        return "🔴 Плохо"
    
    def save_record(self, signal, ping, packet_loss):
        score = self.calculate_score(signal, ping, packet_loss)
        status = self.get_status(score)
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO quality_history (signal_quality, ping_ms, packet_loss, score, status)
            VALUES (?, ?, ?, ?, ?)
        ''', (signal, ping, packet_loss, score, status))
        conn.commit()
        conn.close()
        
        return {"score": score, "status": status}
    
    def get_average_score(self, hours=24):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT AVG(score) FROM quality_history
            WHERE timestamp >= datetime('now', ?)
        ''', (f'-{hours} hours',))
        result = cursor.fetchone()[0]
        conn.close()
        return round(result, 1) if result else None
    
    def start_background_monitoring(self):
        def monitor_loop():
            while self.running:
                try:
                    from network_watcher_light import NetworkManager
                    nm = NetworkManager(None)
                    signal = nm.get_signal_quality()
                    ping = nm.get_ping()
                    loss = nm.measure_packet_loss() or 0
                    self.save_record(signal, ping, loss)
                    time.sleep(300)
                except:
                    time.sleep(300)
        
        threading.Thread(target=monitor_loop, daemon=True).start()
        print("✅ SmartMonitor запущен")
    
    def stop(self):
        self.running = False

# Тест
if __name__ == "__main__":
    sm = SmartMonitor("test.db")
    print("Модуль готов")
