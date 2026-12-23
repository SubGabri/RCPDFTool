"""Rotas HTTP para Pasta Local (Lote) e integração com o Windows Explorer."""

import os

from flask import Blueprint, jsonify, request, send_file

from core.config import logger
from core.convert_service import CONVERT_ACTIONS, convert_files
from core.organizer_service import ORGANIZER_MODELS, organize_pdfs
from core.pdf_service import (
    batch_merge_pdfs,
    compress_pdfs,
    list_compatible_files,
    merge_pdfs,
    split_pdf,
)
from core.security import safe_join, sanitize_filename
from core.windows_system import browse_directory_dialog, browse_pdf_files_dialog, open_in_explorer

local_bp = Blueprint('local', __name__)


@local_bp.route('/api/list-folder', methods=['POST'])
def list_folder():
    data = request.json or {}
    folder_path = data.get('folder_path', '').strip()

    if not folder_path:
        return jsonify({'error': 'Caminho da pasta é obrigatório.'}), 400
    if not os.path.exists(folder_path):
        return jsonify({'error': 'O caminho especificado não existe.'}), 404
    if not os.path.isdir(folder_path):
        return jsonify({'error': 'O caminho especificado não é uma pasta.'}), 400

    try:
        files_list = list_compatible_files(folder_path)
        return jsonify({'files': files_list, 'folder_path': folder_path})
    except Exception as e:
        logger.exception('Erro ao listar pasta %s', folder_path)
        return jsonify({'error': f'Erro ao listar pasta: {str(e)}'}), 500


@local_bp.route('/api/local-action', methods=['POST'])
def local_action():
    data = request.json or {}
    action = data.get('action')
    folder_path = data.get('folder_path', '').strip()
    files_list = data.get('files', [])

    if not folder_path or not os.path.isdir(folder_path):
        return jsonify({'error': 'Pasta inválida ou não informada.'}), 400

    output_dir = os.path.join(folder_path, 'RCPDFTool_Output')
    os.makedirs(output_dir, exist_ok=True)

    try:
        if action == 'merge':
            if data.get('batch_merge', False):
                base_file = data.get('base_file')
                base_pos = data.get('base_pos', 'after')
                if not base_file:
                    return jsonify({'error': 'Arquivo base não especificado.'}), 400
                base_path = safe_join(folder_path, base_file)
                if not os.path.isfile(base_path):
                    return jsonify({'error': 'Arquivo base não encontrado.'}), 404

                target_items = [
                    (safe_join(folder_path, f), f)
                    for f in files_list
                    if f != base_file
                ]
                generated = batch_merge_pdfs(base_path, target_items, output_dir, base_pos=base_pos)
                return jsonify({
                    'message': f'Mesclagem em lote concluída! {len(generated)} arquivos gerados.',
                    'output_file': output_dir,
                })

            output_name = sanitize_filename(data.get('output_name', 'mesclado.pdf'), fallback='mesclado.pdf')
            if not output_name.lower().endswith('.pdf'):
                output_name += '.pdf'
            input_paths = [safe_join(folder_path, f) for f in files_list]
            dest_path = safe_join(output_dir, output_name)
            merge_pdfs(input_paths, dest_path)
            return jsonify({'message': 'Mesclagem concluída!', 'output_file': dest_path})

        if action == 'compress':
            level = data.get('level', 'recommended')
            file_items = [(safe_join(folder_path, f), f) for f in files_list]
            raw_results = compress_pdfs(file_items, output_dir, level=level)
            results = [
                {
                    'name': r['name'],
                    'orig_size': r['orig_size'],
                    'new_size': r['new_size'],
                    'reduction': r['reduction'],
                }
                for r in raw_results
            ]
            return jsonify({'message': 'Compactação concluída!', 'results': results, 'output_dir': output_dir})

        if action == 'split':
            filename = files_list[0] if files_list else ''
            ranges_str = data.get('ranges', '').strip()
            output_name = sanitize_filename(data.get('output_name', 'dividido.pdf'), fallback='dividido.pdf')

            if not filename or not ranges_str:
                return jsonify({'error': 'Arquivo e intervalos de páginas são obrigatórios.'}), 400
            if not output_name.lower().endswith('.pdf'):
                output_name += '.pdf'

            file_path = safe_join(folder_path, filename)
            if not os.path.isfile(file_path):
                return jsonify({'error': 'Arquivo original não encontrado.'}), 404

            dest_path = safe_join(output_dir, output_name)
            split_pdf(file_path, ranges_str, dest_path)
            return jsonify({'message': 'Divisão concluída!', 'output_file': dest_path})

        if action == 'organize':
            model = str(data.get('model', 'chassi')).strip().lower()
            if model not in ORGANIZER_MODELS:
                return jsonify({'error': 'Modelo de identificação inválido.'}), 400
            operation_mode = str(data.get('operation_mode', 'group')).strip().lower()
            attachment_pos = str(data.get('attachment_pos', 'after')).strip().lower()

            file_items = [(safe_join(folder_path, f), f) for f in files_list]
            fixed_attachments = []
            for raw_att in (data.get('fixed_attachments') or []):
                raw_str = str(raw_att or '').strip()
                if not raw_str:
                    continue
                if os.path.isabs(raw_str):
                    norm_att = os.path.normpath(raw_str)
                    if os.path.isfile(norm_att) and norm_att.lower().endswith('.pdf'):
                        fixed_attachments.append((norm_att, os.path.basename(norm_att)))
                else:
                    att_path = safe_join(folder_path, raw_str)
                    if os.path.isfile(att_path) and att_path.lower().endswith('.pdf'):
                        fixed_attachments.append((att_path, os.path.basename(att_path)))

            report = organize_pdfs(
                file_items=file_items,
                output_dir=output_dir,
                model=model,
                operation_mode=operation_mode,
                fixed_attachments=fixed_attachments,
                attachment_pos=attachment_pos,
            )
            generated_count = len(report['generated_files'])
            if generated_count == 0:
                return jsonify({
                    'error': f"Nenhum identificador ({report['model_label']}) foi encontrado nos PDFs selecionados.",
                    'report': {k: v for k, v in report.items() if k != 'generated_files'},
                }), 400

            return jsonify({
                'message': f"Processamento por {report['model_label']} concluído! {generated_count} arquivo(s) gerado(s).",
                'output_file': output_dir,
                'report': {
                    'model': report['model'],
                    'model_label': report['model_label'],
                    'operation_mode': report['operation_mode'],
                    'generated_count': generated_count,
                    'groups': report['groups'],
                    'unmatched': report['unmatched'],
                    'errors': report['errors'],
                    'cross_linked_count': report['cross_linked_count'],
                    'attachments_used': report['attachments_used'],
                    'output_dir': output_dir,
                },
            })

        if action in CONVERT_ACTIONS:
            if not files_list:
                return jsonify({'error': 'Nenhum arquivo especificado.'}), 400
            file_items = [(safe_join(folder_path, f), f) for f in files_list]
            generated_files = convert_files(
                action=action,
                file_items=file_items,
                output_dir=output_dir,
                user_output_name=data.get('output_name', '').strip(),
                merge_output=bool(data.get('merge_output', True)),
                scan_mode=str(data.get('scan_mode', 'original')).strip().lower(),
                auto_crop=bool(data.get('auto_crop', False)),
            )
            if len(generated_files) == 1:
                return jsonify({'message': 'Arquivo convertido com sucesso!', 'output_file': generated_files[0]})
            if len(generated_files) > 1:
                return jsonify({'message': f'{len(generated_files)} arquivos gerados com sucesso!', 'output_file': output_dir})
            return jsonify({'error': 'Nenhum arquivo pôde ser convertido.'}), 400

        return jsonify({'error': 'Ação inválida.'}), 400

    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/local-action (action=%s)', action)
        return jsonify({'error': f'Erro ao processar: {str(e)}'}), 500


@local_bp.route('/api/browse-folder', methods=['POST'])
def browse_folder():
    data = request.json or {}
    initial_dir = data.get('initial_dir', '').strip()
    try:
        selected_path = browse_directory_dialog(initial_dir)
        return jsonify({'folder_path': selected_path})
    except Exception as e:
        logger.exception('Erro em /api/browse-folder')
        return jsonify({'error': f'Não foi possível abrir o seletor de pastas: {str(e)}'}), 500


@local_bp.route('/api/browse-files', methods=['POST'])
def browse_files():
    data = request.json or {}
    initial_dir = data.get('initial_dir', '').strip()
    try:
        paths = browse_pdf_files_dialog(initial_dir)
        return jsonify({'files': [{'path': p, 'name': os.path.basename(p)} for p in paths]})
    except Exception as e:
        logger.exception('Erro em /api/browse-files')
        return jsonify({'error': f'Não foi possível abrir o seletor de arquivos: {str(e)}'}), 500


@local_bp.route('/api/open-folder', methods=['POST'])
def open_folder():
    data = request.json or {}
    target_path = data.get('path', '').strip()
    if not target_path:
        return jsonify({'error': 'Caminho não informado.'}), 400
    try:
        open_in_explorer(target_path)
        return jsonify({'status': 'ok'})
    except FileNotFoundError as e:
        return jsonify({'error': str(e)}), 404
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/open-folder')
        return jsonify({'error': str(e)}), 500


@local_bp.route('/api/local-image')
def local_image():
    folder_path = request.args.get('folder_path', '').strip()
    filename = request.args.get('filename', '').strip()
    if not folder_path or not filename:
        return 'Caminho inválido', 400
    try:
        file_path = safe_join(folder_path, filename)
    except ValueError as e:
        return str(e), 400
    if not os.path.isfile(file_path):
        return 'Arquivo não encontrado', 404
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ('.jpg', '.jpeg', '.png'):
        return 'Tipo de arquivo não permitido', 403
    return send_file(file_path)
