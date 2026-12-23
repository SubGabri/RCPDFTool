"""Ponte segura sob demanda para Acesso Mobile & Scanner sem Fio via Wi-Fi (LAN + QR Code)."""

import base64
import io
import os
import secrets
import shutil
import socket
import threading
from collections import deque
from datetime import datetime

from core.config import logger
from core.security import safe_join, sanitize_filename


def _default_receive_folder():
    desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
    base = desktop if os.path.isdir(desktop) else os.path.expanduser('~')
    return os.path.join(base, 'RCPDFTool_Scanner')


def detect_lan_ip():
    """Descobre o IP IPv4 local da máquina na rede Wi-Fi/LAN sem enviar pacotes externos."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('8.8.8.8', 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith('127.'):
                return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith('127.'):
            return ip
    except Exception:
        pass
    return '127.0.0.1'


def _find_free_port(start_port=5001, end_port=5020):
    for port in range(start_port, end_port + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(('0.0.0.0', port))
                return port
            except OSError:
                continue
    raise RuntimeError('Nenhuma porta livre encontrada entre 5001 e 5020.')


def build_qr_data_uri(url):
    """Gera QR Code em SVG embutido (data URI) 100% offline via segno."""
    import segno
    qr = segno.make(url, error='m')
    buf = io.BytesIO()
    qr.save(buf, kind='svg', scale=6, border=2, dark='#0f172a', light='#ffffff', xmldecl=False)
    b64 = base64.b64encode(buf.getvalue()).decode('ascii')
    return f'data:image/svg+xml;base64,{b64}'


class MobileBridge:
    """Gerencia servidor Waitress temporário em 0.0.0.0:<porta>, token efêmero e pasta de recebimento."""

    def __init__(self):
        self._lock = threading.Lock()
        self.enabled = False
        self.token = ''
        self.port = 5001
        self.lan_ip = '127.0.0.1'
        self.allow_save_to_pc = True
        self.receive_folder = _default_receive_folder()
        self._server = None
        self._thread = None
        self._recent = deque(maxlen=25)

    def is_valid_token(self, provided_token):
        with self._lock:
            if not self.enabled or not self.token or not provided_token:
                return False
            return secrets.compare_digest(str(provided_token), self.token)

    def can_save_to_pc(self):
        with self._lock:
            return bool(self.enabled and self.allow_save_to_pc and self.receive_folder)

    def start(self, flask_app, start_server=True):
        with self._lock:
            if self.enabled:
                return self._status_unlocked()

            self.lan_ip = detect_lan_ip()
            self.token = secrets.token_urlsafe(24)

            if start_server:
                from waitress import create_server
                self.port = _find_free_port(5001, 5020)
                self._server = create_server(flask_app, host='0.0.0.0', port=self.port, threads=6)
                self._thread = threading.Thread(target=self._server.run, daemon=True, name='rcpdf-mobile-wsgi')
                self._thread.start()
                logger.info('Modo Celular ativado em http://%s:%s', self.lan_ip, self.port)
            else:
                self.port = 5001

            self.enabled = True
            return self._status_unlocked()

    def stop(self):
        with self._lock:
            srv = self._server
            self._server = None
            self._thread = None
            self.enabled = False
            self.token = ''
            if srv is not None:
                try:
                    srv.close()
                except Exception as e:
                    logger.warning('Erro ao encerrar servidor mobile: %s', e)
                logger.info('Modo Celular desativado.')
            return self._status_unlocked()

    def update_config(self, allow_save_to_pc=None, receive_folder=None):
        with self._lock:
            if allow_save_to_pc is not None:
                self.allow_save_to_pc = bool(allow_save_to_pc)
            if receive_folder is not None:
                cleaned = str(receive_folder).strip()
                if cleaned:
                    self.receive_folder = os.path.normpath(cleaned)
            return self._status_unlocked()

    def save_files_to_pc(self, file_pairs, action_label=''):
        """Salva arquivos processados do celular na pasta autorizada do PC sem sobrescrever existentes."""
        with self._lock:
            if not self.enabled or not self.allow_save_to_pc or not self.receive_folder:
                raise PermissionError('Salvamento direto no PC não está habilitado.')
            dest_dir = self.receive_folder

        os.makedirs(dest_dir, exist_ok=True)
        saved_names = []
        now_str = datetime.now().strftime('%H:%M:%S')

        for src_path, friendly_name in file_pairs:
            if not os.path.isfile(src_path):
                continue
            safe_name = sanitize_filename(friendly_name, fallback='documento.pdf')
            base, ext = os.path.splitext(safe_name)
            candidate = safe_name
            counter = 2
            while os.path.exists(safe_join(dest_dir, candidate)):
                candidate = f'{base}_{counter}{ext}'
                counter += 1
            dest_path = safe_join(dest_dir, candidate)
            shutil.copy2(src_path, dest_path)
            saved_names.append(candidate)

        if saved_names:
            with self._lock:
                for fname in saved_names:
                    self._recent.appendleft({
                        'name': fname,
                        'time': now_str,
                        'action': action_label,
                        'folder': dest_dir,
                    })

        return saved_names, dest_dir

    def clear_recent(self):
        with self._lock:
            self._recent.clear()
            return self._status_unlocked()

    def get_status(self):
        with self._lock:
            return self._status_unlocked()

    def _status_unlocked(self):
        url = f'http://{self.lan_ip}:{self.port}/mobile?token={self.token}' if self.enabled else ''
        qr_svg = build_qr_data_uri(url) if url else ''
        return {
            'enabled': self.enabled,
            'lan_ip': self.lan_ip,
            'port': self.port,
            'url': url,
            'qr_svg': qr_svg,
            'allow_save_to_pc': self.allow_save_to_pc,
            'receive_folder': self.receive_folder,
            'recent_received': list(self._recent),
        }


mobile_bridge = MobileBridge()
