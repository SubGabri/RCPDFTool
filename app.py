import os
import io
import re
import sys
import uuid
import shutil
import socket
import hashlib
import secrets
import logging
import subprocess
import html as html_escape
import webbrowser
import threading
import time
import winreg
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from logging.handlers import RotatingFileHandler
from urllib.parse import quote, urlparse
from flask import Flask, request, jsonify, render_template, send_file
from werkzeug.exceptions import RequestEntityTooLarge
import fitz  # PyMuPDF

# Evita erros de escrita/flush quando compilado com PyInstaller (console=False)
if sys.stdout is None:
    sys.stdout = open(os.devnull, 'w', encoding='utf-8')
if sys.stderr is None:
    sys.stderr = open(os.devnull, 'w', encoding='utf-8')


def _setup_logging():
    log_base = os.environ.get('LOCALAPPDATA') or os.environ.get('TEMP') or os.path.dirname(os.path.abspath(__file__))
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

ALLOWED_EXTENSIONS = {'.pdf', '.docx', '.doc', '.xlsx', '.xls', '.jpg', '.jpeg', '.png'}
INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
API_TOKEN = secrets.token_urlsafe(32)

# Cache LRU thread-safe para miniaturas de PDF (evita reabrir e re-renderizar PDFs repetidamente)
_THUMB_CACHE = OrderedDict()
_THUMB_CACHE_BYTES = 0
_THUMB_CACHE_LOCK = threading.Lock()
_THUMB_CACHE_MAX_ITEMS = 256
_THUMB_CACHE_MAX_BYTES = 24 * 1024 * 1024  # 24 MB

# Cancelamento cooperativo para estimativa de compactação e lock para diálogo de pastas
_ESTIMATE_LOCK = threading.Lock()
_ESTIMATE_SEQ = {'local': 0, 'upload': 0}
_BROWSE_LOCK = threading.Lock()
_WSGI_SERVER = None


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


def open_pdf_checked(file_path):
    """Abre um PDF verificando se está protegido por senha."""
    doc = fitz.open(file_path)
    if doc.needs_pass:
        doc.close()
        raise ValueError(f'O PDF "{os.path.basename(file_path)}" está protegido por senha e não pode ser processado.')
    return doc


def make_unique_upload_path(download_name):
    """Gera um caminho único dentro de UPLOAD_FOLDER evitando colisões entre requisições concorrentes."""
    safe_name = sanitize_filename(download_name, fallback='saida.bin')
    return os.path.join(UPLOAD_FOLDER, f'out_{uuid.uuid4().hex[:10]}_{safe_name}')

def create_zip_from_files(files, zip_path):
    import zipfile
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
    if not download_name:
        download_name = os.path.basename(file_path)
    resp = send_file(file_path, as_attachment=True, download_name=download_name)
    resp.headers['X-Download-Filename'] = quote(download_name)
    resp.headers['Access-Control-Expose-Headers'] = 'Content-Disposition, X-Download-Filename'
    return resp

if getattr(sys, 'frozen', False):
    # Caminhos do bundle PyInstaller
    template_folder = os.path.join(sys._MEIPASS, 'templates')
    static_folder = os.path.join(sys._MEIPASS, 'static')
    app = Flask(__name__, template_folder=template_folder, static_folder=static_folder)
    UPLOAD_FOLDER = os.path.join(os.environ.get('TEMP', os.path.dirname(os.path.abspath(__file__))), 'RCPDFTool_uploads')
else:
    app = Flask(__name__)
    UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'temp_uploads')

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500 MB por requisição


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_err):
    return jsonify({'error': 'Arquivo muito grande. O limite máximo por envio é de 500 MB.'}), 413


@app.before_request
def enforce_local_api_security():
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

def cleanup_temp_folder(max_age_seconds=3600):
    """Remove arquivos e subpastas temporárias antigas de UPLOAD_FOLDER para não acumular lixo no disco."""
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

# Limpa arquivos temporários de sessões anteriores ao iniciar
cleanup_temp_folder(max_age_seconds=60)

@app.route('/')
def index():
    return render_template('index.html', api_token=API_TOKEN)

@app.route('/api/list-folder', methods=['POST'])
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
                    'size': f"{size_bytes / (1024*1024):.2f} MB" if size_bytes >= 1024*1024 else f"{size_bytes / 1024:.1f} KB",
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

        files_list = [
            {k: v for k, v in item.items() if k != '_path'}
            for item in entries
        ]
        # Ordena por nome
        files_list.sort(key=lambda x: x['name'].lower())
        return jsonify({'files': files_list, 'folder_path': folder_path})
        
    except Exception as e:
        logger.exception('Erro ao listar pasta %s', folder_path)
        return jsonify({'error': f"Erro ao listar pasta: {str(e)}"}), 500

def parse_ranges(ranges_str, total_pages):
    pages = []
    parts = ranges_str.replace(" ", "").split(",")
    for part in parts:
        if not part:
            continue
        if "-" in part:
            subparts = part.split("-")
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
    return list(dict.fromkeys(pages))  # remove duplicates preserving order

def compress_pdf_document(doc, level):
    if level == "extreme":
        dpi = 72
        quality = 30
    elif level == "recommended":
        dpi = 120
        quality = 60
    else:  # low / high quality
        dpi = 200
        quality = 85
        
    doc.scrub(
        metadata=True,
        xml_metadata=True,
        attached_files=True,
        embedded_files=True,
        thumbnails=True,
        reset_fields=True
    )
    
    try:
        doc.rewrite_images(dpi_target=dpi, quality=quality, lossy=True)
    except Exception as e:
        logger.warning('Erro ao comprimir imagens internas do PDF: %s', e)

def _insert_image_into_pdf(out_pdf, img_path):
    try:
        from PIL import Image, ImageOps
        with Image.open(img_path) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info):
                bg = Image.new('RGB', im.size, (255, 255, 255))
                rgba = im.convert('RGBA')
                bg.paste(rgba, mask=rgba.split()[3])
                im = bg
            elif im.mode != 'RGB':
                im = im.convert('RGB')
            buf = io.BytesIO()
            im.save(buf, format='JPEG', quality=95)
            img_bytes = buf.getvalue()
        img_doc = fitz.open(stream=img_bytes, filetype="jpeg")
    except Exception:
        img_doc = fitz.open(img_path)

    with img_doc:
        pdfbytes = img_doc.convert_to_pdf()
    with fitz.open("pdf", pdfbytes) as img_pdf:
        out_pdf.insert_pdf(img_pdf)

def convert_jpg_to_pdf(input_path, output_path):
    with fitz.open() as doc:
        _insert_image_into_pdf(doc, input_path)
        doc.save(output_path, garbage=4, deflate=True)

def convert_images_to_single_pdf(input_paths, output_path):
    with fitz.open() as out_pdf:
        for p in input_paths:
            if os.path.exists(p):
                _insert_image_into_pdf(out_pdf, p)
        out_pdf.save(output_path, garbage=4, deflate=True)

def convert_pdf_to_jpg(input_path, output_dir, base_name):
    generated_files = []
    with open_pdf_checked(input_path) as doc:
        total = len(doc)
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=150)
            if total == 1:
                img_name = f"{base_name}.jpg"
            else:
                img_name = f"{base_name}_pagina_{i+1}.jpg"
            img_path = os.path.join(output_dir, img_name)
            pix.save(img_path)
            generated_files.append(img_path)
    return generated_files

def _render_html_to_pdf(html_content, output_path, landscape=False):
    story = fitz.Story(html=html_content)
    writer = fitz.DocumentWriter(output_path)
    mediabox = fitz.paper_rect('a4-l' if landscape else 'a4')
    where = mediabox + (36, 36, -36, -36)
    more = 1
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()

def _fallback_docx_to_pdf(input_path, output_path):
    from docx import Document
    doc = Document(input_path)
    html_parts = [
        '<html><head><style>'
        'body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.45; color: #111827; }'
        'h1 { font-size: 16pt; margin: 10pt 0 6pt 0; }'
        'h2 { font-size: 13pt; margin: 8pt 0 4pt 0; }'
        'h3 { font-size: 11.5pt; margin: 6pt 0 4pt 0; }'
        'p { margin: 0 0 6pt 0; }'
        'table { border-collapse: collapse; width: 100%; margin: 8pt 0; font-size: 9.5pt; }'
        'td, th { border: 1px solid #9ca3af; padding: 4px 6px; }'
        '</style></head><body>'
    ]
    for para in doc.paragraphs:
        text = html_escape.escape(para.text)
        if not text.strip():
            html_parts.append('<p>&nbsp;</p>')
            continue
        style_name = (para.style.name or '').lower() if para.style else ''
        if 'heading 1' in style_name or 'título 1' in style_name:
            html_parts.append(f'<h1>{text}</h1>')
        elif 'heading 2' in style_name or 'título 2' in style_name:
            html_parts.append(f'<h2>{text}</h2>')
        elif 'heading' in style_name or 'título' in style_name:
            html_parts.append(f'<h3>{text}</h3>')
        else:
            html_parts.append(f'<p>{text}</p>')

    for table in doc.tables:
        html_parts.append('<table>')
        for row in table.rows:
            html_parts.append('<tr>')
            for cell in row.cells:
                cell_text = html_escape.escape(cell.text.strip()).replace('\n', '<br/>')
                html_parts.append(f'<td>{cell_text}</td>')
            html_parts.append('</tr>')
        html_parts.append('</table>')

    if len(html_parts) == 1:
        html_parts.append('<p>&nbsp;</p>')
    html_parts.append('</body></html>')
    _render_html_to_pdf(''.join(html_parts), output_path, landscape=False)

def convert_docx_batch_to_pdf(file_pairs):
    """Converte um ou mais arquivos Word para PDF reutilizando uma única instância COM isolada."""
    if not file_pairs:
        return
    pending_fallback = []
    com_init_error = None

    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        word = None
        try:
            word = win32com.client.DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            for in_path, out_path in file_pairs:
                abs_in = os.path.abspath(in_path)
                abs_out = os.path.abspath(out_path)
                doc = None
                try:
                    doc = word.Documents.Open(abs_in, ReadOnly=True)
                    doc.SaveAs(abs_out, FileFormat=17)  # 17 = wdFormatPDF
                except Exception as item_err:
                    pending_fallback.append((abs_in, abs_out, item_err))
                finally:
                    if doc is not None:
                        try: doc.Close(False)
                        except Exception: pass
                if not (os.path.exists(abs_out) and os.path.getsize(abs_out) > 0):
                    if not any(p[1] == abs_out for p in pending_fallback):
                        pending_fallback.append((abs_in, abs_out, Exception('Saída PDF vazia via Word COM')))
        finally:
            if word is not None:
                try: word.Quit()
                except Exception: pass
            pythoncom.CoUninitialize()
    except Exception as e:
        com_init_error = e
        pending_fallback = [(os.path.abspath(i), os.path.abspath(o), com_init_error) for i, o in file_pairs]

    for abs_in, abs_out, com_err in pending_fallback:
        if abs_in.lower().endswith('.docx'):
            try:
                _fallback_docx_to_pdf(abs_in, abs_out)
                if os.path.exists(abs_out) and os.path.getsize(abs_out) > 0:
                    continue
            except Exception as fallback_err:
                raise Exception(f"Erro ao converter Word para PDF: {fallback_err} (Erro COM: {com_err})")
        raise Exception(f"Erro ao converter arquivo Word para PDF: {com_err}")


def convert_docx_to_pdf(input_path, output_path):
    convert_docx_batch_to_pdf([(input_path, output_path)])

def convert_pdf_to_docx(input_path, output_path):
    abs_in = os.path.abspath(input_path)
    abs_out = os.path.abspath(output_path)
    # Verifica se está protegido por senha antes de chamar pdf2docx
    with open_pdf_checked(abs_in):
        pass
    try:
        from pdf2docx import Converter
        cv = Converter(abs_in)
        try:
            cv.convert(abs_out, start=0, end=None)
        finally:
            cv.close()
        if os.path.exists(abs_out) and os.path.getsize(abs_out) > 0:
            return
    except Exception as primary_err:
        logger.warning('pdf2docx falhou em %s (%s), tentando fallback python-docx', abs_in, primary_err)
        # Fallback usando python-docx + PyMuPDF caso pdf2docx falhe em algum PDF específico
        try:
            from docx import Document
            from docx.shared import Inches
            wdoc = Document()
            with open_pdf_checked(abs_in) as pdf_doc:
                for idx, page in enumerate(pdf_doc):
                    text = page.get_text("text").strip()
                    if text:
                        for line in text.splitlines():
                            wdoc.add_paragraph(line)
                    else:
                        pix = page.get_pixmap(dpi=150)
                        img_stream = io.BytesIO(pix.tobytes("png"))
                        wdoc.add_picture(img_stream, width=Inches(6.0))
                    if idx < len(pdf_doc) - 1:
                        wdoc.add_page_break()
            wdoc.save(abs_out)
            return
        except Exception:
            raise Exception("Erro ao converter PDF para Word: " + str(primary_err))

def _fallback_xlsx_to_pdf(input_path, output_path):
    import openpyxl
    wb = openpyxl.load_workbook(input_path, data_only=True)
    html_parts = [
        '<html><head><style>'
        'body { font-family: sans-serif; font-size: 8.5pt; color: #0f172a; }'
        'h2 { color: #1e293b; font-size: 11pt; margin: 10pt 0 4pt 0; }'
        'table { border-collapse: collapse; width: 100%; margin-bottom: 12pt; }'
        'th { background-color: #334155; color: #ffffff; font-weight: bold; padding: 4px 5px; border: 1px solid #64748b; text-align: left; }'
        'td { padding: 3px 5px; border: 1px solid #cbd5e1; }'
        '</style></head><body>'
    ]
    overall_max_cols = 0
    has_content = False

    for sheet in wb.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        while rows and all(c is None or str(c).strip() == '' for c in rows[-1]):
            rows.pop()
        if not rows:
            continue
        max_col = max((max((idx for idx, val in enumerate(r) if val is not None and str(val).strip() != ''), default=-1) for r in rows), default=-1) + 1
        if max_col <= 0:
            continue
        overall_max_cols = max(overall_max_cols, max_col)
        has_content = True
        html_parts.append(f'<h2>{html_escape.escape(sheet.title)}</h2><table>')
        first_non_empty = True
        for row in rows:
            if all(c is None or str(c).strip() == '' for c in row):
                continue
            html_parts.append('<tr>')
            tag = 'th' if first_non_empty else 'td'
            first_non_empty = False
            for c_idx in range(max_col):
                val = row[c_idx] if c_idx < len(row) and row[c_idx] is not None else ''
                val_str = html_escape.escape(str(val)).replace('\n', '<br/>')
                html_parts.append(f'<{tag}>{val_str}</{tag}>')
            html_parts.append('</tr>')
        html_parts.append('</table>')

    wb.close()
    if not has_content:
        html_parts.append('<p>(Planilha vazia)</p>')
    html_parts.append('</body></html>')
    _render_html_to_pdf(''.join(html_parts), output_path, landscape=(overall_max_cols > 6))

def convert_xlsx_batch_to_pdf(file_pairs):
    """Converte uma ou mais planilhas Excel para PDF reutilizando uma única instância COM isolada."""
    if not file_pairs:
        return
    pending_fallback = []
    com_init_error = None

    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        excel = None
        try:
            excel = win32com.client.DispatchEx("Excel.Application")
            excel.Visible = False
            excel.DisplayAlerts = False
            for in_path, out_path in file_pairs:
                abs_in = os.path.abspath(in_path)
                abs_out = os.path.abspath(out_path)
                wb = None
                temp_xlsx = None
                try:
                    wb = excel.Workbooks.Open(abs_in, ReadOnly=True)
                    try:
                        wb.ExportAsFixedFormat(0, abs_out)  # 0 = xlTypePDF
                    except Exception as exp_err:
                        if abs_in.lower().endswith('.xls'):
                            temp_xlsx = os.path.join(UPLOAD_FOLDER, f"temp_xls_conv_{uuid.uuid4().hex[:8]}.xlsx")
                            wb.SaveAs(os.path.abspath(temp_xlsx), FileFormat=51)  # 51 = .xlsx
                        pending_fallback.append((abs_in, abs_out, temp_xlsx, exp_err))
                except Exception as open_err:
                    pending_fallback.append((abs_in, abs_out, temp_xlsx, open_err))
                finally:
                    if wb is not None:
                        try: wb.Close(False)
                        except Exception: pass
                if not (os.path.exists(abs_out) and os.path.getsize(abs_out) > 0):
                    if not any(p[1] == abs_out for p in pending_fallback):
                        pending_fallback.append((abs_in, abs_out, temp_xlsx, Exception('Saída PDF vazia via Excel COM')))
        finally:
            if excel is not None:
                try: excel.Quit()
                except Exception: pass
            pythoncom.CoUninitialize()
    except Exception as e:
        com_init_error = e
        pending_fallback = [(os.path.abspath(i), os.path.abspath(o), None, com_init_error) for i, o in file_pairs]

    for abs_in, abs_out, temp_xlsx, com_err in pending_fallback:
        target_xlsx = temp_xlsx if (temp_xlsx and os.path.exists(temp_xlsx)) else abs_in
        try:
            if target_xlsx.lower().endswith('.xlsx'):
                _fallback_xlsx_to_pdf(target_xlsx, abs_out)
                if os.path.exists(abs_out) and os.path.getsize(abs_out) > 0:
                    continue
        except Exception as fallback_err:
            raise Exception(f"Erro ao converter planilha para PDF: {fallback_err} (Erro COM: {com_err})")
        finally:
            if temp_xlsx and os.path.exists(temp_xlsx):
                try: os.remove(temp_xlsx)
                except Exception: pass
        raise Exception(f"Erro ao converter planilha Excel para PDF: {com_err}")


def convert_xlsx_to_pdf(input_path, output_path):
    convert_xlsx_batch_to_pdf([(input_path, output_path)])

def convert_pdf_to_excel(input_path, output_path):
    import openpyxl
    try:
        wb = openpyxl.Workbook()
        default_sheet = wb.active
        
        with open_pdf_checked(input_path) as doc:
            if len(doc) == 0:
                wb.save(output_path)
                return

            wb.remove(default_sheet)
            for i, page in enumerate(doc):
                ws = wb.create_sheet(title=f"Pagina {i+1}")
                tables = page.find_tables()
                found_any = False
                if tables:
                    row_idx = 1
                    for table in tables:
                        data = table.extract()
                        if data:
                            found_any = True
                            for row in data:
                                for col_idx, val in enumerate(row):
                                    ws.cell(row=row_idx, column=col_idx+1, value=val)
                                row_idx += 1
                if not found_any:
                    text = page.get_text("text")
                    for row_idx, line in enumerate(text.splitlines()):
                        # Divide por múltiplos espaços ou tabulação para organizar colunas
                        parts = [p.strip() for p in line.split('\t') if p.strip()] if '\t' in line else [p.strip() for p in line.split('  ') if p.strip()]
                        if len(parts) > 1:
                            for col_idx, val in enumerate(parts):
                                ws.cell(row=row_idx+1, column=col_idx+1, value=val)
                        else:
                            ws.cell(row=row_idx+1, column=1, value=line)
        wb.save(output_path)
    except ValueError:
        raise
    except Exception as e:
        raise Exception("Erro ao extrair PDF para Excel: " + str(e))

def _resolve_output_filename(user_output_name, default_base_name, target_ext, default_placeholders):
    """Retorna o nome do arquivo de saída sanitizado quando apenas 1 arquivo está sendo convertido."""
    safe_base = sanitize_filename(default_base_name, fallback='arquivo')
    raw = (user_output_name or '').strip()
    if not raw:
        return f"{safe_base}{target_ext}"
    raw = sanitize_filename(raw, fallback=safe_base)
    if not raw.lower().endswith(target_ext):
        raw += target_ext
    # Se o usuário deixou o placeholder genérico padrão, usa o nome original do arquivo como base
    if raw.lower() in [p.lower() for p in default_placeholders]:
        return f"{safe_base}{target_ext}"
    return raw

@app.route('/api/local-action', methods=['POST'])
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
            batch_merge = data.get('batch_merge', False)
            if batch_merge:
                base_file = data.get('base_file')
                base_pos = data.get('base_pos', 'after')
                
                if not base_file:
                    return jsonify({'error': 'Arquivo base não especificado.'}), 400
                    
                base_path = safe_join(folder_path, base_file)
                if not os.path.isfile(base_path):
                    return jsonify({'error': 'Arquivo base não encontrado.'}), 404
                    
                results_count = 0
                other_files = [f for f in files_list if f != base_file]
                
                with open_pdf_checked(base_path) as base_doc:
                    for filename in other_files:
                        file_path = safe_join(folder_path, filename)
                        if os.path.isfile(file_path):
                            with fitz.open() as out_doc, open_pdf_checked(file_path) as doc:
                                if base_pos == 'before':
                                    out_doc.insert_pdf(base_doc)
                                    out_doc.insert_pdf(doc)
                                else:  # 'after'
                                    out_doc.insert_pdf(doc)
                                    out_doc.insert_pdf(base_doc)
                                    
                                dest_path = safe_join(output_dir, sanitize_filename(filename, fallback='mesclado.pdf'))
                                out_doc.save(dest_path, garbage=4, deflate=True)
                            results_count += 1
                        
                return jsonify({'message': f'Mesclagem em lote concluída! {results_count} arquivos gerados.', 'output_file': output_dir})
            
            else:
                output_name = sanitize_filename(data.get('output_name', 'mesclado.pdf'), fallback='mesclado.pdf')
                if not output_name.lower().endswith('.pdf'):
                    output_name += '.pdf'
                    
                with fitz.open() as out_doc:
                    for filename in files_list:
                        file_path = safe_join(folder_path, filename)
                        if os.path.isfile(file_path):
                            with open_pdf_checked(file_path) as doc:
                                out_doc.insert_pdf(doc)
                            
                    dest_path = safe_join(output_dir, output_name)
                    out_doc.save(dest_path, garbage=4, deflate=True)
                return jsonify({'message': 'Mesclagem concluída!', 'output_file': dest_path})
            
        elif action == 'compress':
            level = data.get('level', 'recommended')
            results = []
            for filename in files_list:
                file_path = safe_join(folder_path, filename)
                if os.path.isfile(file_path):
                    dest_path = safe_join(output_dir, sanitize_filename(f"compactado_{filename}", fallback='compactado.pdf'))
                    with open_pdf_checked(file_path) as doc:
                        compress_pdf_document(doc, level)
                        doc.save(dest_path, garbage=4, deflate=True, use_objstms=True)
                    
                    orig_size = os.path.getsize(file_path)
                    new_size = os.path.getsize(dest_path)
                    reduction = (1 - new_size / orig_size) * 100 if orig_size > 0 else 0
                    results.append({
                        'name': filename,
                        'orig_size': f"{orig_size / (1024*1024):.2f} MB" if orig_size >= 1024*1024 else f"{orig_size / 1024:.1f} KB",
                        'new_size': f"{new_size / (1024*1024):.2f} MB" if new_size >= 1024*1024 else f"{new_size / 1024:.1f} KB",
                        'reduction': f"{reduction:.1f}%"
                    })
            return jsonify({'message': 'Compactação concluída!', 'results': results, 'output_dir': output_dir})
            
        elif action == 'split':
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
                
            with open_pdf_checked(file_path) as doc:
                total_pages = len(doc)
                pages = parse_ranges(ranges_str, total_pages)
                
                if not pages:
                    return jsonify({'error': 'Nenhuma página válida especificada.'}), 400
                    
                with fitz.open() as out_doc:
                    for p in pages:
                        out_doc.insert_pdf(doc, from_page=p, to_page=p)
                    dest_path = safe_join(output_dir, output_name)
                    out_doc.save(dest_path, garbage=4, deflate=True)
            
            return jsonify({'message': 'Divisão concluída!', 'output_file': dest_path})
            
        elif action in ['jpg_to_pdf', 'pdf_to_jpg', 'docx_to_pdf', 'pdf_to_docx', 'xlsx_to_pdf', 'pdf_to_excel']:
            if not files_list:
                return jsonify({'error': 'Nenhum arquivo especificado.'}), 400
            
            generated_files = []
            single_input = (len(files_list) == 1)
            user_output_name = data.get('output_name', '').strip()

            if action == 'docx_to_pdf':
                pairs = []
                for filename in files_list:
                    input_path = safe_join(folder_path, filename)
                    if not os.path.isfile(input_path):
                        continue
                    base_name = sanitize_filename(os.path.splitext(filename)[0], fallback='arquivo')
                    out_fname = _resolve_output_filename(user_output_name, base_name, '.pdf', ['documento_convertido.pdf']) if single_input else f"{base_name}.pdf"
                    dest_path = safe_join(output_dir, out_fname)
                    pairs.append((input_path, dest_path))
                if pairs:
                    convert_docx_batch_to_pdf(pairs)
                    generated_files.extend([dest for _, dest in pairs])
            elif action == 'xlsx_to_pdf':
                pairs = []
                for filename in files_list:
                    input_path = safe_join(folder_path, filename)
                    if not os.path.isfile(input_path):
                        continue
                    base_name = sanitize_filename(os.path.splitext(filename)[0], fallback='arquivo')
                    out_fname = _resolve_output_filename(user_output_name, base_name, '.pdf', ['planilha_convertida.pdf']) if single_input else f"{base_name}.pdf"
                    dest_path = safe_join(output_dir, out_fname)
                    pairs.append((input_path, dest_path))
                if pairs:
                    convert_xlsx_batch_to_pdf(pairs)
                    generated_files.extend([dest for _, dest in pairs])
            else:
                for filename in files_list:
                    input_path = safe_join(folder_path, filename)
                    base_name = sanitize_filename(os.path.splitext(filename)[0], fallback='arquivo')
                    if not os.path.isfile(input_path):
                        continue
                        
                    if action == 'jpg_to_pdf':
                        merge_output = data.get('merge_output', True)
                        if merge_output:
                            out_fname = _resolve_output_filename(
                                user_output_name,
                                base_name if single_input else 'imagens_convertidas',
                                '.pdf',
                                ['imagem_convertida.pdf'] if single_input else []
                            )
                            dest_path = safe_join(output_dir, out_fname)
                            valid_paths = [safe_join(folder_path, f) for f in files_list if os.path.isfile(safe_join(folder_path, f))]
                            convert_images_to_single_pdf(valid_paths, dest_path)
                            generated_files = [dest_path]
                            break
                        else:
                            out_fname = _resolve_output_filename(user_output_name, base_name, '.pdf', ['imagem_convertida.pdf']) if single_input else f"{base_name}.pdf"
                            dest_path = safe_join(output_dir, out_fname)
                            convert_jpg_to_pdf(input_path, dest_path)
                            generated_files.append(dest_path)
                    elif action == 'pdf_to_jpg':
                        imgs = convert_pdf_to_jpg(input_path, output_dir, base_name)
                        generated_files.extend(imgs)
                    elif action == 'pdf_to_docx':
                        out_fname = _resolve_output_filename(user_output_name, base_name, '.docx', ['documento_editavel.docx']) if single_input else f"{base_name}.docx"
                        dest_path = safe_join(output_dir, out_fname)
                        convert_pdf_to_docx(input_path, dest_path)
                        generated_files.append(dest_path)
                    elif action == 'pdf_to_excel':
                        out_fname = _resolve_output_filename(user_output_name, base_name, '.xlsx', ['tabelas_extraidas.xlsx']) if single_input else f"{base_name}.xlsx"
                        dest_path = safe_join(output_dir, out_fname)
                        convert_pdf_to_excel(input_path, dest_path)
                        generated_files.append(dest_path)
                    
            if len(generated_files) == 1:
                return jsonify({'message': 'Arquivo convertido com sucesso!', 'output_file': generated_files[0]})
            elif len(generated_files) > 1:
                return jsonify({'message': f'{len(generated_files)} arquivos gerados com sucesso!', 'output_file': output_dir})
            else:
                return jsonify({'error': 'Nenhum arquivo pôde ser convertido.'}), 400

        else:
            return jsonify({'error': 'Ação inválida.'}), 400
            
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/local-action (action=%s)', action)
        return jsonify({'error': f"Erro ao processar: {str(e)}"}), 500

@app.route('/api/upload-action', methods=['POST'])
def upload_action():
    action = request.form.get('action')
    if not action:
        return jsonify({'error': 'Ação não especificada.'}), 400
        
    try:
        if action == 'merge':
            batch_merge = request.form.get('batch_merge') == 'true'
            temp_filenames = [n.strip() for n in request.form.getlist('temp_filenames') if n.strip()]
            
            if len(temp_filenames) == 1 and ',' in temp_filenames[0]:
                temp_filenames = [n.strip() for n in temp_filenames[0].split(',') if n.strip()]
            
            if temp_filenames:
                temp_paths = [safe_join(UPLOAD_FOLDER, name) for name in temp_filenames]
                original_filenames = [sanitize_filename(n, fallback='arquivo.pdf') for n in request.form.getlist('original_filenames') if n.strip()]
                if len(original_filenames) == 1 and ',' in original_filenames[0] and len(temp_filenames) > 1:
                    original_filenames = [sanitize_filename(n, fallback='arquivo.pdf') for n in original_filenames[0].split(',')]
            else:
                files = request.files.getlist('files')
                if not files or len(files) == 0:
                    return jsonify({'error': 'Nenhum arquivo enviado.'}), 400
                    
                temp_paths = []
                original_filenames = []
                for file in files:
                    if file.filename:
                        safe_orig = sanitize_filename(file.filename, fallback='arquivo.pdf')
                        temp_path_item = make_unique_upload_path(safe_orig)
                        file.save(temp_path_item)
                        temp_paths.append(temp_path_item)
                        original_filenames.append(safe_orig)
            
            if batch_merge:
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
                generated_batch_files = []
                try:
                    file_mappings = list(zip(temp_paths, original_filenames))
                    other_mappings = [m for m in file_mappings if m[0] != base_path]
                    
                    with open_pdf_checked(base_path) as base_doc:
                        for file_path, orig_filename in other_mappings:
                            if os.path.isfile(file_path):
                                with fitz.open() as out_doc, open_pdf_checked(file_path) as doc:
                                    if base_pos == 'before':
                                        out_doc.insert_pdf(base_doc)
                                        out_doc.insert_pdf(doc)
                                    else:  # 'after'
                                        out_doc.insert_pdf(doc)
                                        out_doc.insert_pdf(base_doc)
                                        
                                    dest_path = safe_join(batch_dir, sanitize_filename(orig_filename, fallback='mesclado.pdf'))
                                    out_doc.save(dest_path, garbage=4, deflate=True)
                                generated_batch_files.append(dest_path)
                    
                    for p in temp_paths:
                        try: os.remove(p)
                        except Exception: pass
                    
                    if len(generated_batch_files) == 1:
                        single_file = generated_batch_files[0]
                        dl_name = os.path.basename(single_file)
                        final_single = make_unique_upload_path(dl_name)
                        os.replace(single_file, final_single)
                        return send_download(final_single, dl_name)

                    if not generated_batch_files:
                        return jsonify({'error': 'Nenhum arquivo foi gerado na mesclagem em lote.'}), 400

                    output_zip_path = make_unique_upload_path('mesclados.zip')
                    create_zip_from_files(generated_batch_files, output_zip_path)
                    return send_download(output_zip_path, 'mesclados.zip')
                finally:
                    shutil.rmtree(batch_dir, ignore_errors=True)
                
            else:
                output_name = sanitize_filename(request.form.get('output_name', 'mesclado.pdf'), fallback='mesclado.pdf')
                if not output_name.lower().endswith('.pdf'):
                    output_name += '.pdf'
                    
                output_path = make_unique_upload_path(output_name)
                with fitz.open() as out_doc:
                    for p in temp_paths:
                        if os.path.isfile(p):
                            with open_pdf_checked(p) as doc:
                                out_doc.insert_pdf(doc)
                    out_doc.save(output_path, garbage=4, deflate=True)
                
                for p in temp_paths:
                    try: os.remove(p)
                    except Exception: pass
                        
                return send_download(output_path, output_name)
            
        else:
            # Batch and Single-file actions helper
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
            else:
                temp_filename = request.form.get('temp_filename', '').strip()
                if temp_filename:
                    temp_paths.append(safe_join(UPLOAD_FOLDER, temp_filename))
                    original_filenames.append(sanitize_filename(request.form.get('original_filename', ''), fallback='arquivo'))
                else:
                    file = request.files.get('file')
                    if not file or not file.filename:
                        return jsonify({'error': 'Nenhum arquivo enviado.'}), 400
                    safe_orig = sanitize_filename(file.filename, fallback='arquivo')
                    temp_path = make_unique_upload_path(safe_orig)
                    file.save(temp_path)
                    temp_paths.append(temp_path)
                    original_filenames.append(safe_orig)
                    
            if not temp_paths or not os.path.isfile(temp_paths[0]):
                return jsonify({'error': 'Arquivo original não encontrado. Envie o arquivo novamente.'}), 404
                
            if action in ['jpg_to_pdf', 'pdf_to_jpg', 'docx_to_pdf', 'pdf_to_docx', 'xlsx_to_pdf', 'pdf_to_excel']:
                generated_files = []
                single_input = (len(temp_paths) == 1)
                user_output_name = request.form.get('output_name', '').strip()
                work_dir = os.path.join(UPLOAD_FOLDER, f"conv_{uuid.uuid4().hex[:8]}")
                os.makedirs(work_dir, exist_ok=True)
                try:
                    if action == 'docx_to_pdf':
                        pairs = []
                        for i, temp_path in enumerate(temp_paths):
                            if not os.path.isfile(temp_path):
                                continue
                            orig_name = original_filenames[i] if i < len(original_filenames) else f"arquivo_{i+1}"
                            base_name = sanitize_filename(os.path.splitext(orig_name)[0], fallback=f"arquivo_{i+1}")
                            out_fname = _resolve_output_filename(user_output_name, base_name, '.pdf', ['documento_convertido.pdf']) if single_input else f"{base_name}.pdf"
                            dest_path = safe_join(work_dir, out_fname)
                            pairs.append((temp_path, dest_path))
                        if pairs:
                            convert_docx_batch_to_pdf(pairs)
                            generated_files.extend([dest for _, dest in pairs])
                    elif action == 'xlsx_to_pdf':
                        pairs = []
                        for i, temp_path in enumerate(temp_paths):
                            if not os.path.isfile(temp_path):
                                continue
                            orig_name = original_filenames[i] if i < len(original_filenames) else f"arquivo_{i+1}"
                            base_name = sanitize_filename(os.path.splitext(orig_name)[0], fallback=f"arquivo_{i+1}")
                            out_fname = _resolve_output_filename(user_output_name, base_name, '.pdf', ['planilha_convertida.pdf']) if single_input else f"{base_name}.pdf"
                            dest_path = safe_join(work_dir, out_fname)
                            pairs.append((temp_path, dest_path))
                        if pairs:
                            convert_xlsx_batch_to_pdf(pairs)
                            generated_files.extend([dest for _, dest in pairs])
                    else:
                        for i, temp_path in enumerate(temp_paths):
                            if not os.path.isfile(temp_path):
                                continue
                            orig_name = original_filenames[i] if i < len(original_filenames) else f"arquivo_{i+1}"
                            base_name = sanitize_filename(os.path.splitext(orig_name)[0], fallback=f"arquivo_{i+1}")
                            
                            if action == 'jpg_to_pdf':
                                merge_output = request.form.get('merge_output', 'true') == 'true'
                                if merge_output:
                                    out_fname = _resolve_output_filename(
                                        user_output_name,
                                        base_name if single_input else 'imagens_convertidas',
                                        '.pdf',
                                        ['imagem_convertida.pdf'] if single_input else []
                                    )
                                    dest_path = safe_join(work_dir, out_fname)
                                    valid_paths = [p for p in temp_paths if os.path.isfile(p)]
                                    convert_images_to_single_pdf(valid_paths, dest_path)
                                    generated_files = [dest_path]
                                    break
                                else:
                                    out_fname = _resolve_output_filename(user_output_name, base_name, '.pdf', ['imagem_convertida.pdf']) if single_input else f"{base_name}.pdf"
                                    dest_path = safe_join(work_dir, out_fname)
                                    convert_jpg_to_pdf(temp_path, dest_path)
                                    generated_files.append(dest_path)
                            elif action == 'pdf_to_jpg':
                                imgs = convert_pdf_to_jpg(temp_path, work_dir, base_name)
                                generated_files.extend(imgs)
                            elif action == 'pdf_to_docx':
                                out_fname = _resolve_output_filename(user_output_name, base_name, '.docx', ['documento_editavel.docx']) if single_input else f"{base_name}.docx"
                                dest_path = safe_join(work_dir, out_fname)
                                convert_pdf_to_docx(temp_path, dest_path)
                                generated_files.append(dest_path)
                            elif action == 'pdf_to_excel':
                                out_fname = _resolve_output_filename(user_output_name, base_name, '.xlsx', ['tabelas_extraidas.xlsx']) if single_input else f"{base_name}.xlsx"
                                dest_path = safe_join(work_dir, out_fname)
                                convert_pdf_to_excel(temp_path, dest_path)
                                generated_files.append(dest_path)
                    
                    for tp in temp_paths:
                        try: os.remove(tp)
                        except Exception: pass
                        
                    if len(generated_files) == 1:
                        single_file = generated_files[0]
                        dl_name = os.path.basename(single_file)
                        final_path = make_unique_upload_path(dl_name)
                        os.replace(single_file, final_path)
                        return send_download(final_path, dl_name)
                    elif len(generated_files) > 1:
                        first_base = sanitize_filename(os.path.splitext(original_filenames[0])[0], fallback='arquivos') if original_filenames else "arquivos"
                        if action == 'pdf_to_jpg' and len(temp_paths) == 1:
                            zip_dl_name = f"{first_base}_imagens.zip"
                        else:
                            zip_dl_name = "arquivos_convertidos.zip"
                        output_zip_path = make_unique_upload_path(zip_dl_name)
                        create_zip_from_files(generated_files, output_zip_path)
                        return send_download(output_zip_path, zip_dl_name)
                    else:
                        return jsonify({'error': 'Nenhum arquivo convertido.'}), 400
                finally:
                    shutil.rmtree(work_dir, ignore_errors=True)
                    
            elif action == 'compress':
                level = request.form.get('level', 'recommended')
                compressed_files = []
                work_dir = os.path.join(UPLOAD_FOLDER, f"comp_{uuid.uuid4().hex[:8]}")
                os.makedirs(work_dir, exist_ok=True)
                try:
                    for i, temp_path in enumerate(temp_paths):
                        if not os.path.isfile(temp_path):
                            continue
                        orig_name = original_filenames[i] if i < len(original_filenames) else f"arquivo_{i+1}.pdf"
                        out_name = sanitize_filename(f"compactado_{orig_name}", fallback=f"compactado_{i+1}.pdf")
                        output_path = safe_join(work_dir, out_name)
                        with open_pdf_checked(temp_path) as doc:
                            compress_pdf_document(doc, level)
                            doc.save(output_path, garbage=4, deflate=True, use_objstms=True)
                        compressed_files.append((output_path, out_name))
                        try: os.remove(temp_path)
                        except Exception: pass

                    if len(compressed_files) == 1:
                        src_path, dl_name = compressed_files[0]
                        final_path = make_unique_upload_path(dl_name)
                        os.replace(src_path, final_path)
                        return send_download(final_path, dl_name)
                    elif len(compressed_files) > 1:
                        zip_path = make_unique_upload_path("compactados.zip")
                        create_zip_from_files([p for p, _ in compressed_files], zip_path)
                        return send_download(zip_path, "compactados.zip")
                    else:
                        return jsonify({'error': 'Nenhum arquivo compactado.'}), 400
                finally:
                    shutil.rmtree(work_dir, ignore_errors=True)
                
            elif action == 'split':
                temp_path = temp_paths[0]
                orig_name = original_filenames[0] if original_filenames else 'arquivo.pdf'
                ranges_str = request.form.get('ranges', '').strip()
                if not ranges_str:
                    return jsonify({'error': 'Intervalo de páginas é obrigatório.'}), 400
                    
                with open_pdf_checked(temp_path) as doc:
                    total_pages = len(doc)
                    pages = parse_ranges(ranges_str, total_pages)
                    
                    if not pages:
                        return jsonify({'error': 'Intervalo de páginas inválido.'}), 400
                        
                    out_name = sanitize_filename(f"dividido_{orig_name}", fallback='dividido.pdf')
                    output_path = make_unique_upload_path(out_name)
                    with fitz.open() as out_doc:
                        for p in pages:
                            out_doc.insert_pdf(doc, from_page=p, to_page=p)
                        out_doc.save(output_path, garbage=4, deflate=True)
                
                try: os.remove(temp_path)
                except Exception: pass
                    
                return send_download(output_path, out_name)
                
            else:
                return jsonify({'error': 'Ação inválida.'}), 400

    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/upload-action (action=%s)', action)
        return jsonify({'error': f"Erro ao processar arquivo: {str(e)}"}), 500

@app.route('/api/estimate-compress', methods=['POST'])
def estimate_compress():
    data = request.json or {}
    mode = data.get('mode', 'local')
    paths = []

    try:
        if mode == 'upload':
            temp_filenames = data.get('temp_filenames', [])
            for tf in temp_filenames:
                if not str(tf or '').strip():
                    continue
                full_path = safe_join(UPLOAD_FOLDER, tf)
                if os.path.isfile(full_path) and full_path.lower().endswith('.pdf'):
                    paths.append(full_path)
        else:
            folder_path = data.get('folder_path', '').strip()
            files = data.get('files', [])
            if folder_path and os.path.isdir(folder_path):
                for fname in files:
                    if not str(fname or '').strip():
                        continue
                    full_path = safe_join(folder_path, fname)
                    if os.path.isfile(full_path) and full_path.lower().endswith('.pdf'):
                        paths.append(full_path)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    if not paths:
        return jsonify({'error': 'Nenhum arquivo PDF encontrado para estimar.'}), 400

    def fmt_size(num_bytes):
        if num_bytes >= 1024 * 1024:
            return f"{num_bytes / (1024 * 1024):.2f} MB"
        if num_bytes >= 1024:
            return f"{num_bytes / 1024:.1f} KB"
        return f"{int(num_bytes)} B"

    try:
        mode_key = 'upload' if mode == 'upload' else 'local'
        with _ESTIMATE_LOCK:
            _ESTIMATE_SEQ[mode_key] += 1
            my_seq = _ESTIMATE_SEQ[mode_key]

        orig_total = sum(os.path.getsize(p) for p in paths)

        MAX_EXACT_FILES = 6
        MAX_EXACT_BYTES = 40 * 1024 * 1024  # 40 MB
        is_sample = len(paths) > MAX_EXACT_FILES or orig_total > MAX_EXACT_BYTES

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
                    return jsonify({'cancelled': True}), 499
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
                'size': fmt_size(est_bytes),
                'reduction': round(reduction, 1)
            }

        return jsonify({
            'orig_bytes': orig_total,
            'orig_size': fmt_size(orig_total),
            'file_count': len(paths),
            'is_sample': is_sample,
            'levels': levels_out
        })
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/estimate-compress')
        return jsonify({'error': f"Erro ao calcular tamanho: {str(e)}"}), 500

@app.route('/api/pdf-pages', methods=['POST'])
def pdf_pages():
    data = request.json or {}
    folder_path = data.get('folder_path', '').strip()
    filename = data.get('filename', '').strip()
    temp_filename = data.get('temp_filename', '').strip()
    
    try:
        file_path = None
        if temp_filename:
            file_path = safe_join(UPLOAD_FOLDER, temp_filename)
        elif folder_path and filename:
            file_path = safe_join(folder_path, filename)
            
        if not file_path or not os.path.isfile(file_path):
            return jsonify({'error': 'Arquivo não encontrado.'}), 404
            
        with open_pdf_checked(file_path) as doc:
            total_pages = len(doc)
        return jsonify({'pages': total_pages})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/pdf-pages')
        return jsonify({'error': str(e)}), 500

@app.route('/api/pdf-thumbnail')
def pdf_thumbnail():
    folder_path = request.args.get('folder_path', '').strip()
    filename = request.args.get('filename', '').strip()
    temp_filename = request.args.get('temp_filename', '').strip()
    try:
        page_idx = int(request.args.get('page', 0))
    except ValueError:
        return 'Página inválida', 400
        
    try:
        file_path = None
        if temp_filename:
            file_path = safe_join(UPLOAD_FOLDER, temp_filename)
        elif folder_path and filename:
            file_path = safe_join(folder_path, filename)
            
        if not file_path or not os.path.isfile(file_path):
            return 'Arquivo não encontrado', 404

        st = os.stat(file_path)
        cache_key = (os.path.abspath(file_path), st.st_mtime_ns, st.st_size, page_idx)
        etag = '"' + hashlib.md5(f"{cache_key}".encode('utf-8')).hexdigest() + '"'

        if request.headers.get('If-None-Match') == etag:
            return '', 304, {'ETag': etag, 'Cache-Control': 'private, max-age=3600'}

        img_bytes = _thumb_cache_get(cache_key)
        if img_bytes is None:
            with open_pdf_checked(file_path) as doc:
                if page_idx < 0 or page_idx >= len(doc):
                    return 'Índice de página fora do limite', 400
                    
                page = doc[page_idx]
                pix = page.get_pixmap(dpi=60)
                img_bytes = pix.tobytes("png")
            _thumb_cache_put(cache_key, img_bytes)
            
        resp = send_file(io.BytesIO(img_bytes), mimetype='image/png')
        resp.headers['ETag'] = etag
        resp.headers['Cache-Control'] = 'private, max-age=3600'
        return resp
    except ValueError as e:
        return str(e), 400
    except Exception as e:
        logger.warning('Erro ao gerar miniatura: %s', e)
        return f"Erro: {str(e)}", 500

@app.route('/api/upload-temp', methods=['POST'])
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

        temp_name = f"temp_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}{ext}"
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
        elif ext in ['.jpg', '.jpeg', '.png']:
            total_pages = 1
        
        return jsonify({
            'temp_filename': temp_name,
            'original_filename': safe_orig,
            'pages': total_pages
        })
    except Exception as e:
        logger.exception('Erro em /api/upload-temp')
        return jsonify({'error': f"Erro no processamento do arquivo: {str(e)}"}), 500

@app.route('/api/cleanup-temp', methods=['POST'])
def api_cleanup_temp():
    data = request.json or {}
    temp_filenames = data.get('temp_filenames', [])
    if temp_filenames:
        for name in temp_filenames:
            if name:
                p = os.path.join(UPLOAD_FOLDER, os.path.basename(name))
                if os.path.isfile(p):
                    try: os.remove(p)
                    except Exception: pass
    else:
        cleanup_temp_folder(max_age_seconds=1800)
    return jsonify({'status': 'ok'})

@app.route('/api/browse-folder', methods=['POST'])
def browse_folder():
    data = request.json or {}
    initial_dir = data.get('initial_dir', '').strip()
    if not initial_dir or not os.path.isdir(initial_dir):
        initial_dir = os.path.expanduser('~')

    if not _BROWSE_LOCK.acquire(blocking=False):
        return jsonify({'folder_path': ''})

    selected_path = ''
    try:
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes('-topmost', True)
            selected_path = filedialog.askdirectory(initialdir=initial_dir, title='Selecione a pasta com os arquivos - RCPDFTool')
            root.destroy()
        except Exception:
            try:
                import pythoncom
                import win32com.client
                pythoncom.CoInitialize()
                try:
                    shell = win32com.client.Dispatch("Shell.Application")
                    folder = shell.BrowseForFolder(0, "Selecione a pasta com os arquivos - RCPDFTool", 0, initial_dir)
                    if folder:
                        selected_path = folder.Self.Path
                finally:
                    pythoncom.CoUninitialize()
            except Exception as e:
                return jsonify({'error': f'Não foi possível abrir o seletor de pastas: {str(e)}'}), 500
    finally:
        _BROWSE_LOCK.release()

    if selected_path:
        selected_path = os.path.normpath(selected_path)
    return jsonify({'folder_path': selected_path})

@app.route('/api/open-folder', methods=['POST'])
def open_folder():
    data = request.json or {}
    target_path = data.get('path', '').strip()
    if not target_path:
        return jsonify({'error': 'Caminho não informado.'}), 400
    target_path = os.path.normpath(target_path)
    if not os.path.exists(target_path):
        return jsonify({'error': 'O caminho especificado não existe.'}), 404
    try:
        if os.path.isfile(target_path):
            subprocess.Popen(['explorer', '/select,', target_path])
        elif os.path.isdir(target_path):
            os.startfile(target_path)
        else:
            return jsonify({'error': 'Caminho inválido.'}), 400
        return jsonify({'status': 'ok'})
    except Exception as e:
        logger.exception('Erro em /api/open-folder')
        return jsonify({'error': str(e)}), 500

@app.route('/api/rotate-page', methods=['POST'])
def rotate_page():
    data = request.json or {}
    folder_path = data.get('folder_path', '').strip()
    filename = data.get('filename', '').strip()
    temp_filename = data.get('temp_filename', '').strip()
    try:
        page_idx = int(data.get('page', 0))
        rotation_delta = int(data.get('rotation', 0)) % 360
    except (TypeError, ValueError):
        return jsonify({'error': 'Parâmetros de rotação inválidos.'}), 400

    if rotation_delta == 0:
        return jsonify({'message': 'Nenhuma rotação para aplicar.'})

    try:
        file_path = None
        if temp_filename:
            file_path = safe_join(UPLOAD_FOLDER, temp_filename)
        elif folder_path and filename:
            file_path = safe_join(folder_path, filename)

        if not file_path or not os.path.isfile(file_path):
            return jsonify({'error': 'Arquivo não encontrado.'}), 404

        ext = os.path.splitext(file_path)[1].lower()
        if ext == '.pdf':
            tmp_save = file_path + f".rot_{uuid.uuid4().hex[:6]}.tmp"
            try:
                with open_pdf_checked(file_path) as doc:
                    if page_idx < 0 or page_idx >= len(doc):
                        return jsonify({'error': 'Página inválida.'}), 400
                    page = doc[page_idx]
                    new_rot = (page.rotation + rotation_delta) % 360
                    page.set_rotation(new_rot)
                    doc.save(tmp_save, garbage=2, deflate=True)
                os.replace(tmp_save, file_path)
            except Exception:
                if os.path.exists(tmp_save):
                    try: os.remove(tmp_save)
                    except Exception: pass
                raise
        elif ext in ['.jpg', '.jpeg', '.png']:
            from PIL import Image, ImageOps
            with Image.open(file_path) as im:
                im = ImageOps.exif_transpose(im)
                # PIL rotate é anti-horário; rotation_delta do CSS é horário
                rotated = im.rotate(-rotation_delta, expand=True)
                rotated.save(file_path)
        else:
            return jsonify({'error': 'Formato não suporta rotação direta.'}), 400

        return jsonify({'message': 'Rotação salva no arquivo com sucesso!'})
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.exception('Erro em /api/rotate-page')
        return jsonify({'error': f'Erro ao salvar rotação: {str(e)}'}), 500

@app.route('/api/local-image')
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
    if ext not in ['.jpg', '.jpeg', '.png']:
        return 'Tipo de arquivo não permitido', 403
    return send_file(file_path)

def open_browser():
    time.sleep(1.5)
    webbrowser.open('http://127.0.0.1:5000')

# ───── SYSTEM TRAY ─────
def _exe_path():
    """Retorna o caminho do executável em execução (funciona tanto no PyInstaller quanto em modo de desenvolvimento)."""
    return sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(__file__)

REG_KEY  = r'Software\Microsoft\Windows\CurrentVersion\Run'
REG_NAME = 'RCPDFTool'

def is_startup_enabled():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_READ)
        winreg.QueryValueEx(key, REG_NAME)
        winreg.CloseKey(key)
        return True
    except OSError:
        return False

def set_startup(enabled: bool):
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_ALL_ACCESS)
    if enabled:
        winreg.SetValueEx(key, REG_NAME, 0, winreg.REG_SZ, f'"{_exe_path()}"')
    else:
        try:
            winreg.DeleteValue(key, REG_NAME)
        except FileNotFoundError:
            pass
    winreg.CloseKey(key)

def build_tray_icon():
    from PIL import Image
    # Tenta carregar o ícone customizado da pasta static
    current_dir = os.path.dirname(os.path.abspath(__file__))
    static_icon_path = os.path.join(current_dir, 'static', 'icon.png')
    
    # Se rodando compilado com PyInstaller
    if getattr(sys, 'frozen', False):
        static_icon_path = os.path.join(sys._MEIPASS, 'static', 'icon.png')

    if os.path.exists(static_icon_path):
        try:
            return Image.open(static_icon_path)
        except Exception:
            pass
            
    # Desenho alternativo caso não encontre a imagem
    from PIL import ImageDraw
    size = 64
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, size - 1, size - 1], fill=(22, 101, 216))
    d.text((18, 14), 'RC', fill='white')
    return img

def _is_port_in_use(port=5000):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(('127.0.0.1', port)) == 0

def run_flask():
    global _WSGI_SERVER
    try:
        from waitress import create_server
        logger.info('Iniciando servidor Waitress RCPDFTool em http://127.0.0.1:5000')
        _WSGI_SERVER = create_server(app, host='127.0.0.1', port=5000, threads=8)
        _WSGI_SERVER.run()
    except ImportError:
        logger.info('Waitress indisponível; iniciando Flask em http://127.0.0.1:5000')
        app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)

if __name__ == '__main__':
    # Evita múltiplas instâncias abertas: se já estiver rodando na porta 5000, apenas abre o navegador e encerra
    if _is_port_in_use(5000):
        webbrowser.open('http://127.0.0.1:5000')
        sys.exit(0)

    try:
        import pystray

        # WSGI server in background thread
        flask_thread = threading.Thread(target=run_flask, daemon=True)
        flask_thread.start()

        # Open browser automatically
        threading.Thread(target=open_browser, daemon=True).start()

        # Tray icon
        icon_image = build_tray_icon()

        def on_open(icon, item):
            webbrowser.open('http://127.0.0.1:5000')

        def on_toggle_startup(icon, item):
            set_startup(not is_startup_enabled())

        def on_quit(icon, item):
            logger.info('Encerrando RCPDFTool pelo menu da bandeja.')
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
            icon.stop()
            os._exit(0)

        menu = pystray.Menu(
            pystray.MenuItem('Abrir RCPDFTool', on_open, default=True),
            pystray.MenuItem(
                'Iniciar com o Windows',
                on_toggle_startup,
                checked=lambda item: is_startup_enabled()
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('Sair', on_quit),
        )

        tray = pystray.Icon(REG_NAME, icon_image, 'RCPDFTool', menu)
        tray.run()   # blocks until quit

    except ImportError:
        # Alternativa caso pystray não esteja disponível (modo de desenvolvimento)
        logger.info('pystray indisponível; iniciando servidor em modo console em http://127.0.0.1:5000')
        threading.Thread(target=open_browser, daemon=True).start()
        run_flask()
