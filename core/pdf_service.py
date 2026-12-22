"""Serviços de manipulação de PDF: mesclagem, divisão, compressão, rotação, estimativa e miniaturas."""

import hashlib
import os
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import fitz  # PyMuPDF

from core.config import ALLOWED_EXTENSIONS, format_file_size, logger
from core.security import safe_join, sanitize_filename

# Cache LRU thread-safe para miniaturas de PDF
_THUMB_CACHE = OrderedDict()
_THUMB_CACHE_BYTES = 0
_THUMB_CACHE_LOCK = threading.Lock()
_THUMB_CACHE_MAX_ITEMS = 256
_THUMB_CACHE_MAX_BYTES = 24 * 1024 * 1024  # 24 MB

# Cancelamento cooperativo para estimativa de compactação
_ESTIMATE_LOCK = threading.Lock()
_ESTIMATE_SEQ = {'local': 0, 'upload': 0}


class EstimateCancelledError(Exception):
    """Levantada quando uma nova estimativa substitui a anterior."""


def _thumb_cache_get(key):
    with _THUMB_CACHE_LOCK:
        val = _THUMB_CACHE.get(key)
        if val is not None:
            _THUMB_CACHE.move_to_end(key)
        return val


def _thumb_cache_put(key, img_bytes):
    global _THUMB_CACHE_BYTES
    size = len(img_bytes)
    if size > _THUMB_CACHE_MAX_BYTES // 4:
        return
    with _THUMB_CACHE_LOCK:
        old = _THUMB_CACHE.pop(key, None)
        if old is not None:
            _THUMB_CACHE_BYTES -= len(old)
        _THUMB_CACHE[key] = img_bytes
        _THUMB_CACHE_BYTES += size
        while len(_THUMB_CACHE) > _THUMB_CACHE_MAX_ITEMS or _THUMB_CACHE_BYTES > _THUMB_CACHE_MAX_BYTES:
            _, evicted = _THUMB_CACHE.popitem(last=False)
            _THUMB_CACHE_BYTES -= len(evicted)


def open_pdf_checked(file_path):
    """Abre um PDF verificando se está protegido por senha."""
    doc = fitz.open(file_path)
    if doc.needs_pass:
        doc.close()
        raise ValueError(f'O PDF "{os.path.basename(file_path)}" está protegido por senha e não pode ser processado.')
    return doc


def list_compatible_files(folder_path):
    """Lista arquivos compatíveis da pasta usando os.scandir e contagem paralela de páginas."""
    entries = []
    pdf_indices = []
    with os.scandir(folder_path) as it:
        for entry in it:
            ext = os.path.splitext(entry.name)[1].lower()
            if ext not in ALLOWED_EXTENSIONS:
                continue
            try:
                if not entry.is_file():
                    continue
                size_bytes = entry.stat().st_size
            except OSError:
                continue
            idx = len(entries)
            entries.append({
                'name': entry.name,
                'ext': ext,
                'size': format_file_size(size_bytes),
                'size_bytes': size_bytes,
                'pages': '-',
                '_path': entry.path,
            })
            if ext == '.pdf':
                pdf_indices.append(idx)

    def _count_pdf_pages(item_idx):
        path = entries[item_idx]['_path']
        try:
            with fitz.open(path) as doc:
                return item_idx, ('Protegido' if doc.needs_pass else len(doc))
        except Exception as e:
            logger.warning('Falha ao ler PDF %s: %s', path, e)
            return item_idx, 'Erro'

    if len(pdf_indices) > 8:
        with ThreadPoolExecutor(max_workers=6) as pool:
            for item_idx, pages_val in pool.map(_count_pdf_pages, pdf_indices):
                entries[item_idx]['pages'] = pages_val
    else:
        for item_idx in pdf_indices:
            _, pages_val = _count_pdf_pages(item_idx)
            entries[item_idx]['pages'] = pages_val

    files_list = [{k: v for k, v in item.items() if k != '_path'} for item in entries]
    files_list.sort(key=lambda x: x['name'].lower())
    return files_list


def parse_ranges(ranges_str, total_pages):
    """Interpreta intervalos de páginas (ex: '1-3, 5, 8-10') para índices 0-based sem duplicatas."""
    pages = []
    parts = ranges_str.replace(' ', '').split(',')
    for part in parts:
        if not part:
            continue
        if '-' in part:
            subparts = part.split('-')
            if len(subparts) == 2:
                try:
                    start = int(subparts[0]) - 1
                    end = int(subparts[1]) - 1
                    start = max(0, min(start, total_pages - 1))
                    end = max(0, min(end, total_pages - 1))
                    if start <= end:
                        pages.extend(range(start, end + 1))
                    else:
                        pages.extend(range(start, end - 1, -1))
                except ValueError:
                    pass
        else:
            try:
                p = int(part) - 1
                if 0 <= p < total_pages:
                    pages.append(p)
            except ValueError:
                pass
    return list(dict.fromkeys(pages))


def compress_pdf_document(doc, level):
    """Aplica limpeza de metadados e recompressão de imagens em um fitz.Document."""
    if level == 'extreme':
        dpi, quality = 72, 30
    elif level == 'recommended':
        dpi, quality = 120, 60
    else:
        dpi, quality = 200, 85

    doc.scrub(
        metadata=True,
        xml_metadata=True,
        attached_files=True,
        embedded_files=True,
        thumbnails=True,
        reset_fields=True,
    )

    try:
        doc.rewrite_images(dpi_target=dpi, quality=quality, lossy=True)
    except Exception as e:
        logger.warning('Erro ao comprimir imagens internas do PDF: %s', e)


def merge_pdfs(input_paths, output_path):
    """Mescla uma sequência de PDFs em um único arquivo de saída."""
    with fitz.open() as out_doc:
        for path in input_paths:
            if os.path.isfile(path):
                with open_pdf_checked(path) as doc:
                    out_doc.insert_pdf(doc)
        out_doc.save(output_path, garbage=4, deflate=True)
    return output_path


def batch_merge_pdfs(base_path, target_items, output_dir, base_pos='after'):
    """Anexa um PDF base antes ou depois de cada item [(in_path, output_name), ...] em output_dir."""
    generated = []
    with open_pdf_checked(base_path) as base_doc:
        for file_path, out_name in target_items:
            if not os.path.isfile(file_path):
                continue
            dest_path = safe_join(output_dir, sanitize_filename(out_name, fallback='mesclado.pdf'))
            with fitz.open() as out_doc, open_pdf_checked(file_path) as doc:
                if base_pos == 'before':
                    out_doc.insert_pdf(base_doc)
                    out_doc.insert_pdf(doc)
                else:
                    out_doc.insert_pdf(doc)
                    out_doc.insert_pdf(base_doc)
                out_doc.save(dest_path, garbage=4, deflate=True)
            generated.append(dest_path)
    return generated


def compress_pdfs(file_items, output_dir, level='recommended'):
    """Compacta lista de [(in_path, orig_name), ...] gravando em output_dir e retornando estatísticas."""
    results = []
    for in_path, orig_name in file_items:
        if not os.path.isfile(in_path):
            continue
        out_name = sanitize_filename(f'compactado_{orig_name}', fallback='compactado.pdf')
        dest_path = safe_join(output_dir, out_name)
        with open_pdf_checked(in_path) as doc:
            compress_pdf_document(doc, level)
            doc.save(dest_path, garbage=4, deflate=True, use_objstms=True)

        orig_size = os.path.getsize(in_path)
        new_size = os.path.getsize(dest_path)
        reduction = (1 - new_size / orig_size) * 100 if orig_size > 0 else 0.0
        results.append({
            'path': dest_path,
            'out_name': out_name,
            'name': orig_name,
            'orig_size': format_file_size(orig_size),
            'new_size': format_file_size(new_size),
            'reduction': f'{reduction:.1f}%',
        })
    return results


def split_pdf(input_path, ranges_str, output_path):
    """Extrai páginas especificadas em ranges_str para output_path."""
    with open_pdf_checked(input_path) as doc:
        pages = parse_ranges(ranges_str, len(doc))
        if not pages:
            raise ValueError('Nenhuma página válida especificada.')
        with fitz.open() as out_doc:
            for p in pages:
                out_doc.insert_pdf(doc, from_page=p, to_page=p)
            out_doc.save(output_path, garbage=4, deflate=True)
    return output_path


def estimate_compression(paths, mode='local'):
    """Calcula o tamanho real estimado para os 3 níveis com amostragem e cancelamento cooperativo."""
    mode_key = 'upload' if mode == 'upload' else 'local'
    with _ESTIMATE_LOCK:
        _ESTIMATE_SEQ[mode_key] += 1
        my_seq = _ESTIMATE_SEQ[mode_key]

    orig_total = sum(os.path.getsize(p) for p in paths)
    max_exact_files = 6
    max_exact_bytes = 40 * 1024 * 1024  # 40 MB
    is_sample = len(paths) > max_exact_files or orig_total > max_exact_bytes

    if is_sample:
        idxs = sorted(set([0, len(paths) // 2, len(paths) - 1]))
        target_paths = [paths[i] for i in idxs]
        sample_orig = sum(os.path.getsize(p) for p in target_paths)
    else:
        target_paths = paths
        sample_orig = orig_total

    levels_out = {}
    for level in ('extreme', 'recommended', 'low'):
        compressed_sum = 0
        for p in target_paths:
            if _ESTIMATE_SEQ[mode_key] != my_seq:
                raise EstimateCancelledError()
            with open_pdf_checked(p) as doc:
                compress_pdf_document(doc, level)
                raw_bytes = doc.tobytes(garbage=4, deflate=True, use_objstms=True)
                compressed_sum += len(raw_bytes)

        if is_sample and sample_orig > 0:
            est_bytes = int(round(orig_total * (compressed_sum / sample_orig)))
        else:
            est_bytes = compressed_sum

        reduction = ((1 - est_bytes / orig_total) * 100) if orig_total > 0 else 0.0
        levels_out[level] = {
            'bytes': est_bytes,
            'size': format_file_size(est_bytes),
            'reduction': round(reduction, 1),
        }

    return {
        'orig_bytes': orig_total,
        'orig_size': format_file_size(orig_total),
        'file_count': len(paths),
        'is_sample': is_sample,
        'levels': levels_out,
    }


def get_pdf_thumbnail(file_path, page_idx, if_none_match=None):
    """Retorna (img_bytes_or_None, etag, not_modified) usando cache LRU indexado por mtime."""
    st = os.stat(file_path)
    cache_key = (os.path.abspath(file_path), st.st_mtime_ns, st.st_size, page_idx)
    etag = '"' + hashlib.md5(f'{cache_key}'.encode('utf-8')).hexdigest() + '"'

    if if_none_match and if_none_match == etag:
        return None, etag, True

    img_bytes = _thumb_cache_get(cache_key)
    if img_bytes is None:
        with open_pdf_checked(file_path) as doc:
            if page_idx < 0 or page_idx >= len(doc):
                raise ValueError('Índice de página fora do limite')
            pix = doc[page_idx].get_pixmap(dpi=60)
            img_bytes = pix.tobytes('png')
        _thumb_cache_put(cache_key, img_bytes)

    return img_bytes, etag, False


def rotate_file_page(file_path, page_idx, rotation_delta):
    """Salva rotação permanente em uma página de PDF ou imagem (JPG/PNG)."""
    rotation_delta = rotation_delta % 360
    if rotation_delta == 0:
        return 'Nenhuma rotação para aplicar.'

    ext = os.path.splitext(file_path)[1].lower()
    if ext == '.pdf':
        tmp_save = file_path + f'.rot_{uuid.uuid4().hex[:6]}.tmp'
        try:
            with open_pdf_checked(file_path) as doc:
                if page_idx < 0 or page_idx >= len(doc):
                    raise ValueError('Página inválida.')
                page = doc[page_idx]
                page.set_rotation((page.rotation + rotation_delta) % 360)
                doc.save(tmp_save, garbage=2, deflate=True)
            os.replace(tmp_save, file_path)
        except Exception:
            if os.path.exists(tmp_save):
                try:
                    os.remove(tmp_save)
                except Exception:
                    pass
            raise
    elif ext in ('.jpg', '.jpeg', '.png'):
        from PIL import Image, ImageOps
        with Image.open(file_path) as im:
            im = ImageOps.exif_transpose(im)
            rotated = im.rotate(-rotation_delta, expand=True)
            rotated.save(file_path)
    else:
        raise ValueError('Formato não suporta rotação direta.')

    return 'Rotação salva no arquivo com sucesso!'
