"""Start with Windows, and one running copy only."""
import os
from pathlib import Path
import sys

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def program():
    return Path(os.environ.get("MAG_EXE") or sys.executable)


def installed():
    """True for the copy that the installer made, not for one that runs from a loose folder."""
    return (program().parent / "desinstalar.exe").is_file()


def set_startup(wanted):
    """Turns the automatic start on or off for this user. Returns a problem, or an empty text."""
    if sys.platform != "win32":
        return ""
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            if wanted:
                winreg.SetValueEx(key, "MAG", 0, winreg.REG_SZ, f'"{program()}" --segundo-plano')
            else:
                try:
                    winreg.DeleteValue(key, "MAG")
                except FileNotFoundError:
                    pass
    except OSError as error:
        return f"Não consegui mudar a abertura com o Windows: {error}"
    return ""
