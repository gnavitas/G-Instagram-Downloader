Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
appDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = appDir & "\.venv\Scripts\pythonw.exe"
If fso.FileExists(pythonw) Then
    shell.Run """" & pythonw & """ """ & appDir & "\main.py""", 0, False
Else
    shell.Run "python """ & appDir & "\main.py""", 1, False
End If
