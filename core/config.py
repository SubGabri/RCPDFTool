"""Configurações globais, diretórios temporários, logging rotativo e helpers de arquivo."""

import logging
import os
import shutil
import sys
import time
import uuid
import zipfile
from logging.handlers import RotatingFileHandler
from urllib.parse import quote

from flask import send_file

ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.doc', '.xlsx', '.xls', '.jpg', '.jpeg', '.png'}
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB por requisição

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if getattr(sys, 'frozen', False):
    UPLOAD_FOLDER = os.path.join(os.environ.get('TEMP', BASE_DIR), 'RCPDFTool_uploads')
else:
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'temp_uploads')

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def _setup_logging():
    log_base = os.environ.get('LOCALAPPDATA') or os.environ.get('TEMP') or BASE_DIR
    log_dir = os.path.join(log_base, 'RCPDFTool')
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, 'app.log')

    log = logging.getLogger('rcpdftool')
    log.setLevel(logging.INFO)
    if not log.handlers:
        handler = RotatingFileHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
        log.addHandler(handler)
    return log


logger = _setup_logging()


def format_file_size(num_bytes):
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{int(num_bytes)} B"


def cleanup_temp_folder(max_age_seconds=3600):
    """Remove arquivos e subpastas temporárias antigas de UPLOAD_FOLDER."""
    now = time.time()
    if not os.path.exists(UPLOAD_FOLDER):
        return
    for entry in os.listdir(UPLOAD_FOLDER):
        full_path = os.path.join(UPLOAD_FOLDER, entry)
        try:
            mtime = os.path.getmtime(full_path)
            if (now - mtime) >= max_age_seconds:
                if os.path.isdir(full_path):
                    shutil.rmtree(full_path, ignore_errors=True)
                else:
                    os.remove(full_path)
        except Exception:
            pass


def create_zip_from_files(files, zip_path):
    """Agrupa arquivos em um ZIP resolvendo nomes duplicados automaticamente."""
    used_names = {}
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            if os.path.exists(file_path):
                arcname = os.path.basename(file_path)
                if arcname in used_names:
                    used_names[arcname] += 1
                    base, ext = os.path.splitext(arcname)
                    arcname = f"{base}_{used_names[arcname]}{ext}"
                else:
                    used_names[arcname] = 1
                zf.write(file_path, arcname=arcname)


def send_download(file_path, download_name=None):
    """Retorna resposta de download expondo o nome exato do arquivo em X-Download-Filename."""
    if not download_name:
        download_name = os.path.basename(file_path)
    resp = send_file(file_path, as_attachment=True, download_name=download_name)
    resp.headers['X-Download-Filename'] = quote(download_name)
    resp.headers['Access-Control-Expose-Headers'] = 'Content-Disposition, X-Download-Filename'
    return resp


def make_unique_upload_path(download_name, sanitizer):
    """Gera caminho único dentro de UPLOAD_FOLDER evitando colisões entre requisições."""
    safe_name = sanitizer(download_name, fallback='saida.bin')
    return os.path.join(UPLOAD_FOLDER, f'out_{uuid.uuid4().hex[:10]}_{safe_name}')
