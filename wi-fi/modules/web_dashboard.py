import json
import sqlite3
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
import urllib.parse
import threading

class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        
        if parsed.path == '/':
            self.send_html(self.get_html())
        elif parsed.path == '/api/status':
            self.send_json(self.get_status())
        elif parsed.path == '/api/history':
            self.send_json(self.get_history())
        elif parsed.path == '/api/stats':
            self.send_json(self.get_stats())
        else:
            self.send_error(404)
    
    def send_html(self, content):
        self.send_response(200)
        self.send_header('Content-type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(content.encode('utf-8'))
    
    def send_json(self, data):
        self.send_response(200)
        self.send_header('Content-type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))
    
    def get_html(self):
        return '''
        <!DOCTYPE html>
        <html>
        <head><meta charset="UTF-8"><title>NEURAL_ARCHITECT</title>
        <style>
            body { font-family: Arial; background: #1a1a2e; color: #eee; margin: 0; padding: 20px; }
            h1 { color: #4ecdc4; }
            .cards { display: flex; gap: 20px; flex-wrap: wrap; }
            .card { background: #16213e; border-radius: 10px; padding: 20px; min-width: 150px; }
            .value { font-size: 36px; font-weight: bold; }
            .green { color: #4ecdc4; }
            .red { color: #ff6b6b; }
            table { width: 100%; border-collapse: collapse; margin-top: 20px; }
            th, td { padding: 8px; text-align: left; border-bottom: 1px solid #333; }
            .refresh { position: fixed; bottom: 20px; right: 20px; background: #4ecdc4; color: #1a1a2e; padding: 10px; border-radius: 50%; cursor: pointer; }
        </style>
        </head>
        <body>
            <h1>📡 NEURAL_ARCHITECT PREMIUM++ v8.3</h1>
            <div class="cards" id="cards"></div>
            <h2>📊 История переключений</h2>
            <table id="history"><tr><th>Время</th><th>Откуда</th><th>Куда</th><th>Результат</th></tr></table>
            <div class="refresh" onclick="updateAll()">🔄</div>
            <script>
                function updateAll() {
                    fetch('/api/status').then(r=>r.json()).then(data=>{
                        document.getElementById('cards').innerHTML = `
                            <div class="card"><div class="value">${data.wifi || 'Нет'}</div><div>Текущая сеть</div></div>
                            <div class="card"><div class="value ${data.signal>50?'green':'red'}">${data.signal}%</div><div>Сигнал</div></div>
                            <div class="card"><div class="value ${data.internet?'green':'red'}">${data.internet?'✅ Да':'❌ Нет'}</div><div>Интернет</div></div>
                            <div class="card"><div class="value">${data.ping}ms</div><div>Пинг</div></div>
                            <div class="card"><div class="value">${data.score || 0}</div><div>Качество</div></div>
                        `;
                    });
                    fetch('/api/history').then(r=>r.json()).then(data=>{
                        let html = '<tr><th>Время</th><th>Откуда</th><th>Куда</th><th>Результат</th></tr>';
                        data.forEach(h=>{html+=`<tr><td>${h.time}</td><td>${h.from}</td><td>${h.to}</td><td>${h.result}</td></tr>`;});
                        document.getElementById('history').innerHTML = html;
                    });
                }
                updateAll();
                setInterval(updateAll, 5000);
            </script>
        </body>
        </html>
        '''
    
    def get_status(self):
        try:
            from network_watcher_light import NetworkManager
            nm = NetworkManager(None)
            return {
                "wifi": nm.get_current_wifi() or "Нет",
                "signal": nm.get_signal_quality(),
                "internet": nm.has_internet(),
                "ping": nm.get_ping(),
                "score": 100 - min(100, nm.get_ping() // 2)
            }
        except:
            return {"wifi": "Ошибка", "signal": 0, "internet": False, "ping": 0, "score": 0}
    
    def get_history(self):
        try:
            conn = sqlite3.connect(r"C:\project\wi-fi\statistics.db")
            cursor = conn.cursor()
            cursor.execute('SELECT timestamp, from_ssid, to_ssid, success FROM switch_history ORDER BY timestamp DESC LIMIT 20')
            data = [{"time": str(r[0])[11:19], "from": r[1] or "-", "to": r[2] or "-", "result": "✅" if r[3] else "❌"} for r in cursor.fetchall()]
            conn.close()
            return data
        except:
            return []
    
    def get_stats(self):
        try:
            conn = sqlite3.connect(r"C:\project\wi-fi\statistics.db")
            cursor = conn.cursor()
            cursor.execute('SELECT COUNT(*), SUM(success) FROM switch_history')
            total, success = cursor.fetchone()
            conn.close()
            return {"total": total or 0, "success": success or 0, "failed": (total or 0) - (success or 0)}
        except:
            return {"total": 0, "success": 0, "failed": 0}
    
    def log_message(self, *args):
        pass

def start_web_server(port=8080):
    server = HTTPServer(('0.0.0.0', port), DashboardHandler)
    print(f"🌐 Веб-панель: http://localhost:{port}")
    server.serve_forever()

if __name__ == "__main__":
    start_web_server()
