Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "D:\RCS"
WshShell.Run "start_rcs_web.bat", 0, false