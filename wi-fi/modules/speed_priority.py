import subprocess
import re
import time
import threading

class SpeedBasedPriority:
    def __init__(self, db):
        self.db = db
        self.running = True
        self.start_auto_update()
    
    def test_quality(self, ssid):
        try:
            result = subprocess.run(['ping', '-n', '4', '8.8.8.8'], 
                                   capture_output=True, text=True, timeout=10)
            times = re.findall(r'time[=<](\d+)ms', result.stdout)
            if times:
                avg_ping = sum(int(t) for t in times) / len(times)
                score = max(0, 100 - avg_ping)
                return {"ping": avg_ping, "score": score}
        except:
            pass
        return {"ping": 999, "score": 0}
    
    def update_priorities(self):
        networks = self.db.get_networks()
        if not networks:
            return
        
        speeds = []
        for net in networks:
            ssid = net[0]
            quality = self.test_quality(ssid)
            speeds.append({"ssid": ssid, "score": quality["score"], "priority": net[1]})
        
        speeds.sort(key=lambda x: x["score"], reverse=True)
        
        updated = []
        for i, net in enumerate(speeds):
            new_priority = len(speeds) - i
            if net["priority"] != new_priority:
                self.db.update_priority(net["ssid"], new_priority)
                updated.append({"ssid": net["ssid"], "old": net["priority"], "new": new_priority})
        
        return updated
    
    def get_best(self):
        networks = self.db.get_networks()
        best = None
        best_score = -1
        for net in networks:
            ssid = net[0]
            quality = self.test_quality(ssid)
            if quality["score"] > best_score:
                best_score = quality["score"]
                best = ssid
        return best, best_score
    
    def start_auto_update(self):
        def update_loop():
            while self.running:
                try:
                    self.update_priorities()
                    time.sleep(3600)
                except:
                    time.sleep(3600)
        threading.Thread(target=update_loop, daemon=True).start()
        print("✅ SpeedBasedPriority запущен")
    
    def stop(self):
        self.running = False

if __name__ == "__main__":
    print("Модуль готов")
