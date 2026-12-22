"""Rotas HTTP para Arrastar Arquivos (Rápido): upload temporário local, processamento e limpeza."""

import json
import os
import shutil
import time
import uuid
from urllib.parse import quote

import fitz
from flask import Blueprint, jsonify, request

from core.config import (
    ALLOWED_EXTENSIONS,
    UPLOAD_FOLDER,
    cleanup_temp_folder,
    create_zip_from_files,
    logger,
    make_unique_upload_path,
    send_download,
)
from core.convert_service import CONVERT_ACTIONS, convert_files
from core.organizer_service import ORGANIZER_MODELS, organize_pdfs
from core.pdf_service import batch_merge_pdfs, compress_pdfs, merge_pdfs, split_pdf
from core.security import safe_join, sanitize_filename

upload_bp = Blueprint('upload', __name__)


def _remove_files_quietly(paths):
    for p in paths:
        try:
            if os.path.isfile(p):
                os.remove(p)
        except Exception:
            pass


def _extract_upload_inputs(allow_multi_file_field=False):
    """Normaliza entradas temporárias (temp_filenames/temp_filename) ou arquivos multipart."""
    temp_filenames_list = [n.strip() for n in request.form.getlist('temp_filenames') if n.strip()]
    original_filenames_list = [n.strip() for n in request.form.getlist('original_filenames') if n.strip()]

    temp_paths = []
    original_filenames = []

    if temp_filenames_list:
        if len(temp_filenames_list) == 1 and ',' in temp_filenames_list[0]:
            temp_names = [n.strip() for n in temp_filenames_list[0].split(',') if n.strip()]
        else:
            temp_names = temp_filenames_list

        if len(original_filenames_list) == 1 and ',' in original_filenames_list[0] and len(temp_names) > 1:
            original_filenames = [sanitize_filename(n, fallback='arquivo') for n in original_filenames_list[0].split(',')]
        else:
            original_filenames = [sanitize_filename(n, fallback='arquivo') for n in original_filenames_list]

        for name in temp_names:
            temp_paths.append(safe_join(UPLOAD_FOLDER, name))
        return temp_paths, original_filenames

    temp_filename = request.form.get('temp_filename', '').strip()
    if temp_filename:
        temp_paths.append(safe_join(UPLOAD_FOLDER, temp_filename))
        original_filenames.append(sanitize_filename(request.form.get('original_filename', ''), fallback='arquivo'))
        return temp_paths, original_filenames

    if allow_multi_file_field:
        files = request.files.getlist('files')
        for file in files:
            if file and file.filename:
                safe_orig = sanitize_filename(file.filename, fallback='arquivo.pdf')
                saved_path = make_unique_upload_path(safe_orig, sanitize_filename)
                file.save(saved_path)
                temp_paths.append(saved_path)
                original_filenames.append(safe_orig)
        return temp_paths, original_filenames

    file = request.files.get('file')
    if file and file.filename:
        safe_orig = sanitize_filename(file.filename, fallback='arquivo')
        saved_path = make_unique_upload_path(safe_orig, sanitize_filename)
        file.save(saved_path)
        temp_paths.append(saved_path)
        original_filenames.append(safe_orig)

    return temp_paths, original_filenames


@upload_bp.route('/api/upload-temp', methods=['POST'])
def upload_temp():
    cleanup_temp_folder(max_age_seconds=7200)
    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify({'error': 'Nenhum arquivo enviado.'}), 400

    try:
        safe_orig = sanitize_filename(file.filename, fallback='arquivo')
        ext = os.path.splitext(safe_orig)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            return jsonify({'error': f'Tipo de arquivo não suportado ({ext or "sem extensão"}).'}), 400

        temp_name = f'temp_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}'
        temp_path = os.path.join(UPLOAD_FOLDER, temp_name)
        file.save(temp_path)

        total_pages = '-'
        if ext == '.pdf':
            try:
                with fitz.open(temp_path) as doc:
                    total_pages = 'Protegido' if doc.needs_pass else len(doc)
            except Exception as e:
                logger.warning('Falha ao ler PDF enviado %s: %s', safe_orig, e)
                total_pages = '-'
        elif ext in ('.jpg', '.jpeg', '.png'):
            total_pages = 1

        return jsonify({
            'temp_filename': temp_name,
            'original_filename': safe_orig,
            'pages': total_pages,
        })
    except Exception as e:
        logger.exception('Erro em /api/upload-temp')
        return jsonify({'error': f'Erro no processamento do arquivo: {str(e)}'}), 500


@upload_bp.route('/api/cleanup-temp', methods=['POST'])
def api_cleanup_temp():
    data = request.json or {}
    temp_filenames = data.get('temp_filenames', [])
    if temp_filenames:
        for name in temp_filenames:
            if name:
                p = os.path.join(UPLOAD_FOLDER, os.path.basename(str(name)))
                if os.path.isfile(p):
                    try:
                        os.remove(p)
                    except Exception:
                        pass
    else:
        cleanup_temp_folder(max_age_seconds=1800)
    return jsonify({'status': 'ok'})


@upload_bp.route('/api/upload-action', methods=['POST'])
def upload_action():
    action = request.form.get('action')
    if not action:
        return jsonify({'error': 'Ação não especificada.'}), 400

    try:
        temp_paths, original_filenames = _extract_upload_inputs(allow_multi_file_field=(action == 'merge'))
        if not temp_paths:
            return jsonify({'error': 'Nenhum arquivo enviado.'}), 400

        if action == 'merge':
            if request.form.get('batch_merge') == 'true':
                base_file_temp = request.form.get('base_file_temp', '').strip()
                base_file = request.form.get('base_file', '').strip()
                base_pos = request.form.get('base_pos', 'after')

                if base_file_temp:
                    base_path = safe_join(UPLOAD_FOLDER, base_file_temp)
                elif base_file:
                    base_path = safe_join(UPLOAD_FOLDER, base_file)
                else:
                    return jsonify({'error': 'Arquivo base não especificado.'}), 400

                if not os.path.isfile(base_path):
                    return jsonify({'error': 'Arquivo base não encontrado.'}), 404

                batch_dir = os.path.join(UPLOAD_FOLDER, f'batch_output_{uuid.uuid4().hex[:8]}')
                os.makedirs(batch_dir, exist_ok=True)
                try:
                    target_items = [
                        (p, original_filenames[i] if i < len(original_filenames) else f'arquivo_{i + 1}.pdf')
                        for i, p in enumerate(temp_paths)
                        if p != base_path
                    ]
                    generated = batch_merge_pdfs(base_path, target_items, batch_dir, base_pos=base_pos)
                    _remove_files_quietly(temp_paths)

                    if len(generated) == 1:
                        dl_name = os.path.basename(generated[0])
                        final_single = make_unique_upload_path(dl_name, sanitize_filename)
                        os.replace(generated[0], final_single)
                        return send_download(final_single, dl_name)
                    if not generated:
                        return jsonify({'error': 'Nenhum arquivo foi gerado na mesclagem em lote.'}), 400

                    output_zip = make_unique_upload_path('mesclados.zip', sanitize_filename)
                    create_zip_from_files(generated, output_zip)
                    return send_download(output_zip, 'mesclados.zip')
                finally:
                    shutil.rmtree(batch_dir, ignore_errors=True)

            output_name = sanitize_filename(request.form.get('output_name', 'mesclado.pdf'), fallback='mesclado.pdf')
            if not output_name.lower().endswith('.pdf'):
                output_name += '.pdf'
            output_path = make_unique_upload_path(output_name, sanitize_filename)
            merge_pdfs(temp_paths, output_path)
            _remove_files_quietly(temp_paths)
            return send_download(output_path, output_name)

        if not os.path.isfile(temp_paths[0]):
            return jsonify({'error': 'Arquivo original não encontrado. Envie o arquivo novamente.'}), 404

        if action in CONVERT_ACTIONS:
            work_dir = os.path.join(UPLOAD_FOLDER, f'conv_{uuid.uuid4().hex[:8]}')
            os.makedirs(work_dir, exist_ok=True)
            try:
                file_items = [
                    (p, original_filenames[i] if i < len(original_filenames) else f'arquivo_{i + 1}')
                    for i, p in enumerate(temp_paths)
                ]
                generated = convert_files(
                    action=action,
                    file_items=file_items,
                    output_dir=work_dir,
                    user_output_name=request.form.get('output_name', '').strip(),
                    merge_output=(request.form.get('merge_output', 'true') == 'true'),
                )
                _remove_files_quietly(temp_paths)

                if len(generated) == 1:
                    dl_name = os.path.basename(generated[0])
                    final_path = make_unique_upload_path(dl_name, sanitize_filename)
                    os.replace(generated[0], final_path)
                    return send_download(final_path, dl_name)
                if len(generated) > 1:
                    first_base = sanitize_filename(os.path.splitext(original_filenames[0])[0], fallback='arquivos') if original_filenames else 'arquivos'
                    zip_dl_name = f'{first_base}_imagens.zip' if (action == 'pdf_to_jpg' and len(temp_paths) == 1) else 'arquivos_convertidos.zip'
                    output_zip = make_unique_upload_path(zip_dl_name, sanitize_filename)
                    create_zip_from_files(generated, output_zip)
                    return send_download(output_zip, zip_dl_name)
                return jsonify({'error': 'Nenhum arquivo convertido.'}), 400
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)

        if action == 'compress':
            level = request.form.get('level', 'recommended')
            work_dir = os.path.join(UPLOAD_FOLDER, f'comp_{uuid.uuid4().hex[:8]}')
            os.makedirs(work_dir, exist_ok=True)
            try:
                file_items = [
                    (p, original_filenames[i] if i < len(original_filenames) else f'arquivo_{i + 1}.pdf')
                    for i, p in enumerate(temp_paths)
                ]
                results = compress_pdfs(file_items, work_dir, level=level)
                _remove_files_quietly(temp_paths)

                if len(results) == 1:
                    dl_name = results[0]['out_name']
                    final_path = make_unique_upload_path(dl_name, sanitize_filename)
                    os.replace(results[0]['path'], final_path)
                    return send_download(final_path, dl_name)
                if len(results) > 1:
                    zip_path = make_unique_upload_path('compactados.zip', sanitize_filename)
                    create_zip_from_files([r['path'] for r in results], zip_path)
                    return send_download(zip_path, 'compactados.zip')
                return jsonify({'error': 'Nenhum arquivo compactado.'}), 400
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)

        if action == 'split':
            ranges_str = request.form.get('ranges', '').strip()
            if not ranges_str:
                return jsonify({'error': 'Intervalo de páginas é obrigatório.'}), 400
            orig_name = original_filenames[0] if original_filenames else 'arquivo.pdf'
            out_name = sanitize_filename(f'dividido_{orig_name}', fallback='dividido.pdf')
            output_path = make_unique_upload_path(out_name, sanitize_filename)
            split_pdf(temp_paths[0], ranges_str, output_path)
            _remove_files_quietly(temp_paths)
            return send_download(output_path, out_name)

        if action == 'organize':
            model = request.form.get('model', 'chassi').strip().lower()
            if model not in ORGANIZER_MODELS:
                return jsonify({'error': 'Modelo de identificação inválido.'}), 400
            operation_mode = request.form.get('operation_mode', 'group').strip().lower()
            attachment_pos = request.form.get('attachment_pos', 'after').strip().lower()

            raw_att_temps = [n.strip() for n in request.form.getlist('fixed_attachment_temps') if n.strip()]
            att_temp_set = set()
            fixed_attachments = []
            temp_to_orig = {
                p: (original_filenames[i] if i < len(original_filenames) else f'arquivo_{i + 1}.pdf')
                for i, p in enumerate(temp_paths)
            }
            for tf in raw_att_temps:
                att_path = safe_join(UPLOAD_FOLDER, tf)
                if os.path.isfile(att_path):
                    att_temp_set.add(att_path)
                    fixed_attachments.append((att_path, temp_to_orig.get(att_path, os.path.basename(att_path))))

            file_items = [
                (p, temp_to_orig[p])
                for p in temp_paths
                if p not in att_temp_set
            ]

            work_dir = os.path.join(UPLOAD_FOLDER, f'org_{uuid.uuid4().hex[:8]}')
            os.makedirs(work_dir, exist_ok=True)
            try:
                report = organize_pdfs(
                    file_items=file_items,
                    output_dir=work_dir,
                    model=model,
                    operation_mode=operation_mode,
                    fixed_attachments=fixed_attachments,
                    attachment_pos=attachment_pos,
                )
                _remove_files_quietly(temp_paths)

                generated = report['generated_files']
                summary_payload = {
                    'model': report['model'],
                    'model_label': report['model_label'],
                    'operation_mode': report['operation_mode'],
                    'generated_count': len(generated),
                    'groups': report['groups'][:40],
                    'unmatched': report['unmatched'][:40],
                    'errors': report['errors'][:20],
                    'cross_linked_count': report['cross_linked_count'],
                    'attachments_used': report['attachments_used'],
                }

                if not generated:
                    return jsonify({
                        'error': f"Nenhum identificador ({report['model_label']}) foi encontrado nos PDFs enviados.",
                        'report': summary_payload,
                    }), 400

                if len(generated) == 1:
                    dl_name = os.path.basename(generated[0])
                    final_path = make_unique_upload_path(dl_name, sanitize_filename)
                    os.replace(generated[0], final_path)
                    resp = send_download(final_path, dl_name)
                else:
                    zip_dl_name = f"renomeados_{model}.zip"
                    zip_path = make_unique_upload_path(zip_dl_name, sanitize_filename)
                    create_zip_from_files(generated, zip_path)
                    resp = send_download(zip_path, zip_dl_name)

                resp.headers['X-Organize-Report'] = quote(json.dumps(summary_payload, ensure_ascii=False))
                resp.headers['Access-Control-Expose-Headers'] = 'Content-Disposition, X-Download-Filename, X-Organize-Report'
                return resp
            finally:
                shutil.rmtree(work_dir, ignore_errors=True)

        return jsonify({'error': 'Ação inválida.'}), 400

    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/upload-action (action=%s)', action)
        return jsonify({'error': f'Erro ao processar arquivo: {str(e)}'}), 500
