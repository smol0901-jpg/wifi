import os
import sys
import json
from datetime import datetime

sys.path.append(r"C:\project\wi-fi")

from network_watcher_light import NetworkManager, Database, MessageQueue

class NetworkAPI:
    def __init__(self):
        os.chdir(r"C:\project\wi-fi")
        self.db = Database()
        self.net = NetworkManager(self.db)
    
    def get_current_wifi(self):
        return self.net.get_current_wifi() or ""
    
    def get_signal(self):
        return self.net.get_signal_quality()
    
    def has_internet(self):
        return self.net.has_internet()
    
    def get_ping(self):
        return self.net.get_ping()
    
    def get_status(self):
        return {
            "wifi": self.get_current_wifi(),
            "signal": self.get_signal(),
            "internet": self.has_internet(),
            "ping": self.get_ping()
        }

if __name__ == "__main__":
    api = NetworkAPI()
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == "status":
            print(json.dumps(api.get_status()))
        elif cmd == "wifi":
            print(api.get_current_wifi())
        elif cmd == "signal":
            print(api.get_signal())
        elif cmd == "internet":
            print("true" if api.has_internet() else "false")
        elif cmd == "ping":
            print(api.get_ping())
