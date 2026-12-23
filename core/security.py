"""Proteções de segurança local e escopo restrito para Modo Celular (CSRF, Origin e path safety)."""

import os
import re
import secrets
from urllib.parse import urlparse

from flask import g, jsonify, request

from core.config import logger

INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
API_TOKEN = secrets.token_urlsafe(32)

MOBILE_ALLOWED_API_PATHS = {
    '/api/upload-temp',
    '/api/upload-action',
    '/api/cleanup-temp',
    '/api/estimate-compress',
    '/api/pdf-pages',
    '/api/pdf-thumbnail',
    '/api/rotate-page',
}


def is_local_request():
    """Retorna True somente quando a requisição vem da própria máquina (loopback)."""
    return request.remote_addr in ('127.0.0.1', '::1', None)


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
    """Valida Origin e token de sessão (desktop 127.0.0.1 com acesso total; mobile apenas rotas de upload)."""
    if not request.path.startswith('/api/'):
        return None

    provided_token = request.headers.get('X-RCPDF-Token') or request.args.get('token', '')
    origin = request.headers.get('Origin')

    # 1. Sessão Desktop local (127.0.0.1 + API_TOKEN)
    if is_local_request() and provided_token and secrets.compare_digest(provided_token, API_TOKEN):
        if origin:
            parsed = urlparse(origin)
            if parsed.hostname not in ('127.0.0.1', 'localhost'):
                logger.warning('Origem bloqueada em %s: %s', request.path, origin)
                return jsonify({'error': 'Origem não autorizada.'}), 403
        g.auth_scope = 'local'
        return None

    # 2. Sessão Mobile via Wi-Fi (somente quando ativada + MOBILE_TOKEN válido + rota permitida)
    from core.mobile_bridge import mobile_bridge
    if mobile_bridge.is_valid_token(provided_token):
        if request.path not in MOBILE_ALLOWED_API_PATHS:
            logger.warning('Rota local bloqueada para sessão mobile: %s', request.path)
            return jsonify({'error': 'Acesso restrito ao computador local.'}), 403
        if origin:
            parsed = urlparse(origin)
            req_host = (request.host or '').split(':')[0]
            if parsed.hostname not in ('127.0.0.1', 'localhost', mobile_bridge.lan_ip, req_host):
                logger.warning('Origem externa bloqueada na sessão mobile em %s: %s', request.path, origin)
                return jsonify({'error': 'Origem não autorizada.'}), 403
        g.auth_scope = 'mobile'
        return None

    logger.warning('Token inválido ou ausente em %s (ip=%s)', request.path, request.remote_addr)
    return jsonify({'error': 'Sessão inválida ou não autorizada. Recarregue a página.'}), 403
