Set UAC = CreateObject("Shell.Application")
UAC.ShellExecute "C:\project\wi-fi\run_admin.bat", "", "C:\project\wi-fi", "runas", 1
