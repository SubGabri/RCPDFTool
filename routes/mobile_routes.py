"""Rotas HTTP do Modo Celular & Scanner sem Fio (QR Code, PWA manifest e controle local)."""

import os

from flask import Blueprint, current_app, jsonify, render_template, request

from core.config import logger
from core.mobile_bridge import mobile_bridge
from core.security import is_local_request

mobile_bp = Blueprint('mobile', __name__)


@mobile_bp.route('/manifest.json')
def pwa_manifest():
    return jsonify({
        'name': 'RCPDFTool — Scanner & PDF Offline',
        'short_name': 'RCPDFTool',
        'start_url': '/mobile',
        'display': 'standalone',
        'background_color': '#0b1120',
        'theme_color': '#6366f1',
        'icons': [
            {
                'src': '/static/icon.png',
                'sizes': '192x192',
                'type': 'image/png',
            }
        ],
    })


@mobile_bp.route('/mobile')
def mobile_index():
    token = request.args.get('token', '').strip()
    if not mobile_bridge.is_valid_token(token):
        return (
            '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
            '<title>RCPDFTool Mobile</title>'
            '<style>body{font-family:sans-serif;background:#0b1120;color:#e2e8f0;display:flex;'
            'align-items:center;justify-content:center;min-height:100vh;margin:0;padding:1.5rem;text-align:center;}'
            '.box{max-width:420px;background:#1e293b;border:1px solid #334155;border-radius:16px;padding:1.75rem;}'
            'h2{margin:0 0 .75rem 0;font-size:1.25rem;}p{color:#94a3b8;line-height:1.5;margin:0;}</style>'
            '</head><body><div class="box"><h2>📱 Sessão Mobile Inativa</h2>'
            '<p>O Modo Celular está desligado ou este QR Code expirou. Ative o botão <strong>📱 Celular</strong> '
            'no RCPDFTool do computador e escaneie o novo QR Code.</p></div></body></html>'
        ), 403

    status = mobile_bridge.get_status()
    return render_template(
        'index.html',
        api_token=token,
        mobile_mode=True,
        mobile_save_enabled=bool(status['allow_save_to_pc'] and status['receive_folder']),
        mobile_receive_folder_name=os.path.basename(status['receive_folder'] or 'RCPDFTool_Scanner'),
    )


@mobile_bp.route('/api/mobile/status', methods=['GET'])
def mobile_status():
    if not is_local_request():
        return jsonify({'error': 'Acesso restrito ao computador local.'}), 403
    return jsonify(mobile_bridge.get_status())


@mobile_bp.route('/api/mobile/toggle', methods=['POST'])
def mobile_toggle():
    if not is_local_request():
        return jsonify({'error': 'Acesso restrito ao computador local.'}), 403
    data = request.json or {}
    want_enabled = bool(data.get('enabled', not mobile_bridge.enabled))
    try:
        if want_enabled:
            start_srv = not bool(current_app.config.get('TESTING'))
            status = mobile_bridge.start(current_app._get_current_object(), start_server=start_srv)
        else:
            status = mobile_bridge.stop()
        return jsonify(status)
    except Exception as e:
        logger.exception('Erro ao alternar Modo Celular')
        return jsonify({'error': f'Erro ao iniciar Modo Celular: {str(e)}'}), 500


@mobile_bp.route('/api/mobile/config', methods=['POST'])
def mobile_config():
    if not is_local_request():
        return jsonify({'error': 'Acesso restrito ao computador local.'}), 403
    data = request.json or {}
    allow_save = data.get('allow_save_to_pc')
    folder = data.get('receive_folder')
    try:
        status = mobile_bridge.update_config(
            allow_save_to_pc=allow_save if allow_save is not None else None,
            receive_folder=folder if folder is not None else None,
        )
        return jsonify(status)
    except Exception as e:
        logger.exception('Erro ao atualizar configuração mobile')
        return jsonify({'error': str(e)}), 500


@mobile_bp.route('/api/mobile/clear-recent', methods=['POST'])
def mobile_clear_recent():
    if not is_local_request():
        return jsonify({'error': 'Acesso restrito ao computador local.'}), 403
    return jsonify(mobile_bridge.clear_recent())
