Set WshShell = CreateObject("WScript.Shell")
WshShell.Run "pythonw.exe " & Chr(34) & WshShell.CurrentDirectory & "\network_watcher_final.py" & Chr(34), 0, False
Set WshShell = Nothing
