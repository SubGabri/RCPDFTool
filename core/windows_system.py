"""Integração com o Windows: seletor nativo de pastas, Explorer, System Tray e inicialização automática."""

import os
import socket
import subprocess
import sys
import threading
import winreg

from core.config import BASE_DIR

REG_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
REG_NAME = 'RCPDFTool'

_BROWSE_LOCK = threading.Lock()


def browse_directory_dialog(initial_dir=''):
    """Abre o diálogo nativo de seleção de pasta protegido contra cliques duplos."""
    if not initial_dir or not os.path.isdir(initial_dir):
        initial_dir = os.path.expanduser('~')

    if not _BROWSE_LOCK.acquire(blocking=False):
        return ''

    selected_path = ''
    try:
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)
            selected_path = filedialog.askdirectory(
                initialdir=initial_dir,
                title='Selecione a pasta com os arquivos - RCPDFTool',
            )
            root.destroy()
        except Exception:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                shell = win32com.client.Dispatch('Shell.Application')
                folder = shell.BrowseForFolder(0, 'Selecione a pasta com os arquivos - RCPDFTool', 0, initial_dir)
                if folder:
                    selected_path = folder.Self.Path
            finally:
                pythoncom.CoUninitialize()
    finally:
        _BROWSE_LOCK.release()

    return os.path.normpath(selected_path) if selected_path else ''


def browse_pdf_files_dialog(initial_dir=''):
    """Abre o diálogo nativo do Windows para selecionar um ou mais PDFs (ex.: anexos fixos)."""
    if not initial_dir or not os.path.isdir(initial_dir):
        initial_dir = os.path.expanduser('~')

    if not _BROWSE_LOCK.acquire(blocking=False):
        return []

    selected = []
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        files = filedialog.askopenfilenames(
            initialdir=initial_dir,
            title='Selecione o(s) PDF(s) fixo(s) para anexar - RCPDFTool',
            filetypes=[('Arquivos PDF', '*.pdf')],
        )
        root.destroy()
        if files:
            selected = [os.path.normpath(p) for p in files if p and os.path.isfile(p)]
    finally:
        _BROWSE_LOCK.release()

    return selected


def open_in_explorer(target_path):
    """Abre uma pasta no Windows Explorer ou seleciona o arquivo especificado."""
    norm = os.path.normpath(target_path)
    if not os.path.exists(norm):
        raise FileNotFoundError('O caminho especificado não existe.')
    if os.path.isfile(norm):
        subprocess.Popen(['explorer', '/select,', norm])
    elif os.path.isdir(norm):
        os.startfile(norm)
    else:
        raise ValueError('Caminho inválido.')


def _exe_path():
    """Retorna o caminho do executável em execução (PyInstaller ou script Python)."""
    return sys.executable if getattr(sys, 'frozen', False) else os.path.join(BASE_DIR, 'app.py')


def is_startup_enabled():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_READ)
        winreg.QueryValueEx(key, REG_NAME)
        winreg.CloseKey(key)
        return True
    except OSError:
        return False


def set_startup(enabled: bool):
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_ALL_ACCESS)
    if enabled:
        winreg.SetValueEx(key, REG_NAME, 0, winreg.REG_SZ, f'"{_exe_path()}"')
    else:
        try:
            winreg.DeleteValue(key, REG_NAME)
        except FileNotFoundError:
            pass
    winreg.CloseKey(key)


def build_tray_icon():
    from PIL import Image
    static_icon_path = os.path.join(
        sys._MEIPASS if getattr(sys, 'frozen', False) else BASE_DIR,
        'static',
        'icon.png',
    )
    if os.path.exists(static_icon_path):
        try:
            return Image.open(static_icon_path)
        except Exception:
            pass

    from PIL import ImageDraw
    size = 64
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, size - 1, size - 1], fill=(22, 101, 216))
    d.text((18, 14), 'RC', fill='white')
    return img


def is_port_in_use(port=5000):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(('127.0.0.1', port)) == 0
