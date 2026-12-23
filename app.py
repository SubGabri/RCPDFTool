"""Entrypoint do RCPDFTool: inicialização Flask/Waitress, segurança local e System Tray."""

import os
import sys
import threading
import time
import webbrowser

from flask import Flask, jsonify, render_template
from werkzeug.exceptions import RequestEntityTooLarge

# Evita erros de escrita/flush quando compilado com PyInstaller (console=False)
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')

from core.config import MAX_UPLOAD_BYTES, cleanup_temp_folder, logger
from core.mobile_bridge import mobile_bridge
from core.security import API_TOKEN, enforce_local_api_security, is_local_request
from core.windows_system import (
    REG_NAME,
    build_tray_icon,
    is_port_in_use,
    is_startup_enabled,
    set_startup,
)
from routes import register_blueprints

_WSGI_SERVER = None


def create_app():
    if getattr(sys, 'frozen', False):
        template_folder = os.path.join(sys._MEIPASS, 'templates')
        static_folder = os.path.join(sys._MEIPASS, 'static')
        flask_app = Flask(__name__, template_folder=template_folder, static_folder=static_folder)
    else:
        flask_app = Flask(__name__)

    flask_app.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_BYTES

    @flask_app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        return jsonify({'error': 'Arquivo muito grande. O limite máximo por envio é de 500 MB.'}), 413

    flask_app.before_request(enforce_local_api_security)

    @flask_app.route('/')
    def index():
        if not is_local_request():
            return (
                '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="UTF-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
                '<title>RCPDFTool</title></head><body style="font-family:sans-serif;background:#0b1120;'
                'color:#e2e8f0;display:flex;align-items:center;justify-content:center;min-height:100vh;'
                'text-align:center;padding:1.5rem;"><div><h2>📱 Use o QR Code do Modo Celular</h2>'
                '<p style="color:#94a3b8;">Escaneie o QR Code exibido no botão <strong>📱 Celular</strong> do RCPDFTool no computador.</p>'
                '</div></body></html>'
            ), 403
        return render_template(
            'index.html',
            api_token=API_TOKEN,
            mobile_mode=False,
            mobile_save_enabled=False,
            mobile_receive_folder_name='',
        )

    register_blueprints(flask_app)
    return flask_app


# Limpa arquivos temporários de sessões anteriores ao iniciar
cleanup_temp_folder(max_age_seconds=60)
app = create_app()


def open_browser():
    time.sleep(1.5)
    webbrowser.open('http://127.0.0.1:5000')


def run_server():
    global _WSGI_SERVER
    try:
        from waitress import create_server
        logger.info('Iniciando servidor Waitress RCPDFTool em http://127.0.0.1:5000')
        _WSGI_SERVER = create_server(app, host='127.0.0.1', port=5000, threads=8)
        _WSGI_SERVER.run()
    except ImportError:
        logger.info('Waitress indisponível; iniciando Flask em http://127.0.0.1:5000')
        app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)


def main():
    # Evita múltiplas instâncias abertas na porta 5000
    if is_port_in_use(5000):
        webbrowser.open('http://127.0.0.1:5000')
        sys.exit(0)

    try:
        import pystray

        threading.Thread(target=run_server, daemon=True).start()
        threading.Thread(target=open_browser, daemon=True).start()

        icon_image = build_tray_icon()

        def on_open(_icon, _item):
            webbrowser.open('http://127.0.0.1:5000')

        def on_toggle_startup(_icon, _item):
            set_startup(not is_startup_enabled())

        def on_quit(icon, _item):
            logger.info('Encerrando RCPDFTool pelo menu da bandeja.')
            icon.visible = False
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem('Abrir RCPDFTool', on_open, default=True),
            pystray.MenuItem(
                'Iniciar com o Windows',
                on_toggle_startup,
                checked=lambda _item: is_startup_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('Sair', on_quit),
        )

        tray = pystray.Icon(REG_NAME, icon_image, 'RCPDFTool', menu)
        try:
            tray.run()
        finally:
            mobile_bridge.stop()
            if _WSGI_SERVER is not None:
                try:
                    _WSGI_SERVER.close()
                except Exception:
                    pass
            cleanup_temp_folder(max_age_seconds=0)
            for h in list(logger.handlers):
                try:
                    h.flush()
                    h.close()
                except Exception:
                    pass
        sys.exit(0)

    except ImportError:
        logger.info('pystray indisponível; iniciando servidor em modo console em http://127.0.0.1:5000')
        threading.Thread(target=open_browser, daemon=True).start()
        run_server()


if __name__ == '__main__':
    main()
