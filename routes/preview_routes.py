"""Rotas HTTP de pré-visualização: contagem de páginas, miniaturas em cache, rotação e estimativa."""

import io
import os

from flask import Blueprint, g, jsonify, request, send_file

from core.config import UPLOAD_FOLDER, logger
from core.pdf_service import (
    EstimateCancelledError,
    estimate_compression,
    get_pdf_thumbnail,
    open_pdf_checked,
    rotate_file_page,
)
from core.security import safe_join

preview_bp = Blueprint('preview', __name__)


def _resolve_target_file(folder_path='', filename='', temp_filename=''):
    if getattr(g, 'auth_scope', 'local') == 'mobile':
        if folder_path or filename:
            raise PermissionError('Acesso a pastas do computador não é permitido no Modo Celular.')
        if temp_filename:
            return safe_join(UPLOAD_FOLDER, temp_filename)
        return None
    if temp_filename:
        return safe_join(UPLOAD_FOLDER, temp_filename)
    if folder_path and filename:
        return safe_join(folder_path, filename)
    return None


@preview_bp.route('/api/estimate-compress', methods=['POST'])
def estimate_compress():
    data = request.json or {}
    mode = data.get('mode', 'local')
    if getattr(g, 'auth_scope', 'local') == 'mobile' and mode != 'upload':
        return jsonify({'error': 'Acesso a pastas do computador não é permitido no Modo Celular.'}), 403
    paths = []

    try:
        if mode == 'upload':
            for tf in data.get('temp_filenames', []):
                if not str(tf or '').strip():
                    continue
                full_path = safe_join(UPLOAD_FOLDER, tf)
                if os.path.isfile(full_path) and full_path.lower().endswith('.pdf'):
                    paths.append(full_path)
        else:
            folder_path = data.get('folder_path', '').strip()
            if folder_path and os.path.isdir(folder_path):
                for fname in data.get('files', []):
                    if not str(fname or '').strip():
                        continue
                    full_path = safe_join(folder_path, fname)
                    if os.path.isfile(full_path) and full_path.lower().endswith('.pdf'):
                        paths.append(full_path)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    if not paths:
        return jsonify({'error': 'Nenhum arquivo PDF encontrado para estimar.'}), 400

    try:
        result = estimate_compression(paths, mode=mode)
        return jsonify(result)
    except EstimateCancelledError:
        return jsonify({'cancelled': True}), 499
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/estimate-compress')
        return jsonify({'error': f'Erro ao calcular tamanho: {str(e)}'}), 500


@preview_bp.route('/api/pdf-pages', methods=['POST'])
def pdf_pages():
    data = request.json or {}
    try:
        file_path = _resolve_target_file(
            folder_path=data.get('folder_path', '').strip(),
            filename=data.get('filename', '').strip(),
            temp_filename=data.get('temp_filename', '').strip(),
        )
        if not file_path or not os.path.isfile(file_path):
            return jsonify({'error': 'Arquivo não encontrado.'}), 404

        with open_pdf_checked(file_path) as doc:
            total_pages = len(doc)
        return jsonify({'pages': total_pages})
    except PermissionError as e:
        return jsonify({'error': str(e)}), 403
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/pdf-pages')
        return jsonify({'error': str(e)}), 500


@preview_bp.route('/api/pdf-thumbnail')
def pdf_thumbnail():
    try:
        page_idx = int(request.args.get('page', 0))
    except ValueError:
        return 'Página inválida', 400

    try:
        file_path = _resolve_target_file(
            folder_path=request.args.get('folder_path', '').strip(),
            filename=request.args.get('filename', '').strip(),
            temp_filename=request.args.get('temp_filename', '').strip(),
        )
        if not file_path or not os.path.isfile(file_path):
            return 'Arquivo não encontrado', 404

        img_bytes, etag, not_modified = get_pdf_thumbnail(
            file_path,
            page_idx,
            if_none_match=request.headers.get('If-None-Match'),
        )
        if not_modified:
            return '', 304, {'ETag': etag, 'Cache-Control': 'private, max-age=3600'}

        resp = send_file(io.BytesIO(img_bytes), mimetype='image/png')
        resp.headers['ETag'] = etag
        resp.headers['Cache-Control'] = 'private, max-age=3600'
        return resp
    except PermissionError as e:
        return str(e), 403
    except ValueError as e:
        return str(e), 400
    except Exception as e:
        logger.warning('Erro ao gerar miniatura: %s', e)
        return f'Erro: {str(e)}', 500


@preview_bp.route('/api/rotate-page', methods=['POST'])
def rotate_page():
    data = request.json or {}
    try:
        page_idx = int(data.get('page', 0))
        rotation_delta = int(data.get('rotation', 0)) % 360
    except (TypeError, ValueError):
        return jsonify({'error': 'Parâmetros de rotação inválidos.'}), 400

    try:
        file_path = _resolve_target_file(
            folder_path=data.get('folder_path', '').strip(),
            filename=data.get('filename', '').strip(),
            temp_filename=data.get('temp_filename', '').strip(),
        )
        if not file_path or not os.path.isfile(file_path):
            return jsonify({'error': 'Arquivo não encontrado.'}), 404

        msg = rotate_file_page(file_path, page_idx, rotation_delta)
        return jsonify({'message': msg})
    except PermissionError as e:
        return jsonify({'error': str(e)}), 403
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/rotate-page')
        return jsonify({'error': f'Erro ao salvar rotação: {str(e)}'}), 500
