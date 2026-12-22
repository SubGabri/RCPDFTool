"""Proteções de segurança local: token de sessão CSRF, validação de origem e path safety."""

import os
import re
import secrets
from urllib.parse import urlparse

from flask import jsonify, request

from core.config import logger

INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
API_TOKEN = secrets.token_urlsafe(32)


def sanitize_filename(name, fallback='arquivo'):
    """Remove separadores de caminho e caracteres inválidos do Windows mantendo o nome legível."""
    raw = str(name or '').strip()
    raw = raw.replace('\\', '/').split('/')[-1]
    raw = INVALID_WIN_CHARS.sub('_', raw).strip(' .')
    if not raw or raw in ('.', '..'):
        return fallback
    return raw


def safe_join(base_dir, filename):
    """Garante que o caminho final permaneça estritamente dentro de base_dir (bloqueia path traversal)."""
    raw = str(filename or '').strip()
    if not raw or '/' in raw or '\\' in raw or raw in ('.', '..') or '\x00' in raw:
        raise ValueError('Nome de arquivo inválido.')
    base_abs = os.path.abspath(base_dir)
    target_abs = os.path.abspath(os.path.join(base_abs, raw))
    if os.path.commonpath([base_abs, target_abs]) != base_abs or target_abs == base_abs:
        raise ValueError('Caminho de arquivo fora do diretório permitido.')
    return target_abs


def enforce_local_api_security():
    """Middleware before_request: valida Origin local e token de sessão em rotas /api/*."""
    if not request.path.startswith('/api/'):
        return None

    origin = request.headers.get('Origin')
    if origin:
        parsed = urlparse(origin)
        if parsed.hostname not in ('127.0.0.1', 'localhost'):
            logger.warning('Origem bloqueada em %s: %s', request.path, origin)
            return jsonify({'error': 'Origem não autorizada.'}), 403

    provided_token = request.headers.get('X-RCPDF-Token') or request.args.get('token', '')
    if not provided_token or not secrets.compare_digest(provided_token, API_TOKEN):
        logger.warning('Token inválido ou ausente em %s', request.path)
        return jsonify({'error': 'Sessão inválida ou não autorizada. Recarregue a página.'}), 403

    return None
