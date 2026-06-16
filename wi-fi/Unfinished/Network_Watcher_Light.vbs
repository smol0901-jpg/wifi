Set WshShell = CreateObject("WScript.Shell")
Dim currentFolder
currentFolder = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\"))
WshShell.Run "pythonw.exe """ & currentFolder & "network_watcher_light.py""", 0, False
Set WshShell = Nothing
