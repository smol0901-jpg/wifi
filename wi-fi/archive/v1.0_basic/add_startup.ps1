$ShortcutPath = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\NetworkWatcher.lnk"
$TargetPath = "C:\project\wi-fi\start_hidden.vbs"
$WScriptShell = New-Object -ComObject WScript.Shell
$Shortcut = $WScriptShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $TargetPath
$Shortcut.WorkingDirectory = "C:\project\wi-fi"
$Shortcut.Save()
Write-Host "Автозагрузка добавлена" -ForegroundColor Green
