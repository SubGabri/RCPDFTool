"""Suíte de conversões offline: Imagens, Word, Excel e PDF (com batch COM DispatchEx e fallbacks Python)."""

import html as html_escape
import io
import os
import re
import uuid
from datetime import datetime

import fitz  # PyMuPDF

from core.config import UPLOAD_FOLDER, logger
from core.pdf_service import open_pdf_checked
from core.scanner_service import SCAN_MODES, process_scanned_image
from core.security import safe_join, sanitize_filename

CONVERT_ACTIONS = {'jpg_to_pdf', 'pdf_to_jpg', 'docx_to_pdf', 'pdf_to_docx', 'xlsx_to_pdf', 'pdf_to_excel'}


def _insert_image_into_pdf(out_pdf, img_path, scan_mode='original', auto_crop=False):
    scan_mode = (scan_mode or 'original').strip().lower()
    if scan_mode not in SCAN_MODES:
        scan_mode = 'original'

    if scan_mode != 'original' or auto_crop:
        try:
            img_bytes, _ = process_scanned_image(img_path, scan_mode=scan_mode, auto_crop=bool(auto_crop))
            img_doc = fitz.open(stream=img_bytes, filetype='jpeg')
            with img_doc:
                pdfbytes = img_doc.convert_to_pdf()
            with fitz.open('pdf', pdfbytes) as img_pdf:
                out_pdf.insert_pdf(img_pdf)
            return
        except Exception as e:
            logger.warning('Falha no Modo Scanner para %s (usando modo original): %s', img_path, e)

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
        img_doc = fitz.open(stream=img_bytes, filetype='jpeg')
    except Exception:
        img_doc = fitz.open(img_path)

    with img_doc:
        pdfbytes = img_doc.convert_to_pdf()
    with fitz.open('pdf', pdfbytes) as img_pdf:
        out_pdf.insert_pdf(img_pdf)


def convert_jpg_to_pdf(input_path, output_path, scan_mode='original', auto_crop=False):
    with fitz.open() as doc:
        _insert_image_into_pdf(doc, input_path, scan_mode=scan_mode, auto_crop=auto_crop)
        doc.save(output_path, garbage=4, deflate=True)


def convert_images_to_single_pdf(input_paths, output_path, scan_mode='original', auto_crop=False):
    with fitz.open() as out_pdf:
        for p in input_paths:
            if os.path.exists(p):
                _insert_image_into_pdf(out_pdf, p, scan_mode=scan_mode, auto_crop=auto_crop)
        out_pdf.save(output_path, garbage=4, deflate=True)


def convert_pdf_to_jpg(input_path, output_dir, base_name):
    generated_files = []
    with open_pdf_checked(input_path) as doc:
        total = len(doc)
        for i, page in enumerate(doc):
            pix = page.get_pixmap(dpi=150)
            img_name = f'{base_name}.jpg' if total == 1 else f'{base_name}_pagina_{i + 1}.jpg'
            img_path = safe_join(output_dir, sanitize_filename(img_name, fallback=f'pagina_{i + 1}.jpg'))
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
    """Converte arquivos Word para PDF reutilizando uma única instância COM isolada (DispatchEx)."""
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
            word = win32com.client.DispatchEx('Word.Application')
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
                        try:
                            doc.Close(False)
                        except Exception:
                            pass
                if not (os.path.exists(abs_out) and os.path.getsize(abs_out) > 0):
                    if not any(p[1] == abs_out for p in pending_fallback):
                        pending_fallback.append((abs_in, abs_out, Exception('Saída PDF vazia via Word COM')))
        finally:
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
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
                raise Exception(f'Erro ao converter Word para PDF: {fallback_err} (Erro COM: {com_err})')
        raise Exception(f'Erro ao converter arquivo Word para PDF: {com_err}')


def convert_docx_to_pdf(input_path, output_path):
    convert_docx_batch_to_pdf([(input_path, output_path)])


def convert_pdf_to_docx(input_path, output_path):
    abs_in = os.path.abspath(input_path)
    abs_out = os.path.abspath(output_path)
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
        try:
            from docx import Document
            from docx.shared import Inches
            wdoc = Document()
            with open_pdf_checked(abs_in) as pdf_doc:
                for idx, page in enumerate(pdf_doc):
                    text = page.get_text('text').strip()
                    if text:
                        for line in text.splitlines():
                            wdoc.add_paragraph(line)
                    else:
                        pix = page.get_pixmap(dpi=150)
                        img_stream = io.BytesIO(pix.tobytes('png'))
                        wdoc.add_picture(img_stream, width=Inches(6.0))
                    if idx < len(pdf_doc) - 1:
                        wdoc.add_page_break()
            wdoc.save(abs_out)
            return
        except Exception:
            raise Exception('Erro ao converter PDF para Word: ' + str(primary_err))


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
    """Converte planilhas Excel para PDF reutilizando uma única instância COM isolada (DispatchEx)."""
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
            excel = win32com.client.DispatchEx('Excel.Application')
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
                            temp_xlsx = os.path.join(UPLOAD_FOLDER, f'temp_xls_conv_{uuid.uuid4().hex[:8]}.xlsx')
                            wb.SaveAs(os.path.abspath(temp_xlsx), FileFormat=51)
                        pending_fallback.append((abs_in, abs_out, temp_xlsx, exp_err))
                except Exception as open_err:
                    pending_fallback.append((abs_in, abs_out, temp_xlsx, open_err))
                finally:
                    if wb is not None:
                        try:
                            wb.Close(False)
                        except Exception:
                            pass
                if not (os.path.exists(abs_out) and os.path.getsize(abs_out) > 0):
                    if not any(p[1] == abs_out for p in pending_fallback):
                        pending_fallback.append((abs_in, abs_out, temp_xlsx, Exception('Saída PDF vazia via Excel COM')))
        finally:
            if excel is not None:
                try:
                    excel.Quit()
                except Exception:
                    pass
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
            raise Exception(f'Erro ao converter planilha para PDF: {fallback_err} (Erro COM: {com_err})')
        finally:
            if temp_xlsx and os.path.exists(temp_xlsx):
                try:
                    os.remove(temp_xlsx)
                except Exception:
                    pass
        raise Exception(f'Erro ao converter planilha Excel para PDF: {com_err}')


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
                ws = wb.create_sheet(title=f'Pagina {i + 1}')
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
                                    ws.cell(row=row_idx, column=col_idx + 1, value=val)
                                row_idx += 1
                if not found_any:
                    text = page.get_text('text')
                    for row_idx, line in enumerate(text.splitlines()):
                        parts = [p.strip() for p in line.split('\t') if p.strip()] if '\t' in line else [p.strip() for p in line.split('  ') if p.strip()]
                        if len(parts) > 1:
                            for col_idx, val in enumerate(parts):
                                ws.cell(row=row_idx + 1, column=col_idx + 1, value=val)
                        else:
                            ws.cell(row=row_idx + 1, column=1, value=line)
        wb.save(output_path)
    except ValueError:
        raise
    except Exception as e:
        raise Exception('Erro ao extrair PDF para Excel: ' + str(e))


_CAMERA_GENERIC_NAME_RE = re.compile(r'^(?:\d{10,}|image|photo|img|camera)$', re.IGNORECASE)


def _friendly_image_base_name(orig_name, fallback='scanner'):
    base = sanitize_filename(os.path.splitext(orig_name)[0], fallback=fallback)
    if _CAMERA_GENERIC_NAME_RE.match(base):
        return f"scanner_{datetime.now().strftime('%d-%m_%Hh%M')}"
    return base


def resolve_output_filename(user_output_name, default_base_name, target_ext, default_placeholders):
    """Retorna o nome do arquivo de saída sanitizado quando apenas 1 arquivo está sendo convertido."""
    safe_base = sanitize_filename(default_base_name, fallback='arquivo')
    raw = (user_output_name or '').strip()
    if not raw:
        return f'{safe_base}{target_ext}'
    raw = sanitize_filename(raw, fallback=safe_base)
    if not raw.lower().endswith(target_ext):
        raw += target_ext
    if raw.lower() in [p.lower() for p in default_placeholders]:
        return f'{safe_base}{target_ext}'
    return raw


def convert_files(action, file_items, output_dir, user_output_name='', merge_output=True, scan_mode='original', auto_crop=False):
    """
    Orquestrador unificado de conversões usado tanto no Modo Local quanto no Modo Upload.
    file_items: lista de tuplas (input_path, original_name).
    Retorna lista de caminhos dos arquivos gerados em output_dir.
    """
    valid_items = [(p, n) for p, n in file_items if os.path.isfile(p)]
    if not valid_items:
        return []

    single_input = (len(valid_items) == 1)
    generated_files = []

    if action == 'docx_to_pdf':
        pairs = []
        for in_path, orig_name in valid_items:
            base_name = sanitize_filename(os.path.splitext(orig_name)[0], fallback='arquivo')
            out_fname = resolve_output_filename(user_output_name, base_name, '.pdf', ['documento_convertido.pdf']) if single_input else f'{base_name}.pdf'
            pairs.append((in_path, safe_join(output_dir, out_fname)))
        convert_docx_batch_to_pdf(pairs)
        return [dest for _, dest in pairs]

    if action == 'xlsx_to_pdf':
        pairs = []
        for in_path, orig_name in valid_items:
            base_name = sanitize_filename(os.path.splitext(orig_name)[0], fallback='arquivo')
            out_fname = resolve_output_filename(user_output_name, base_name, '.pdf', ['planilha_convertida.pdf']) if single_input else f'{base_name}.pdf'
            pairs.append((in_path, safe_join(output_dir, out_fname)))
        convert_xlsx_batch_to_pdf(pairs)
        return [dest for _, dest in pairs]

    if action == 'jpg_to_pdf' and merge_output:
        first_base = _friendly_image_base_name(valid_items[0][1], fallback='imagens_convertidas')
        multi_default = f"scanner_{datetime.now().strftime('%d-%m_%Hh%M')}" if _CAMERA_GENERIC_NAME_RE.match(sanitize_filename(os.path.splitext(valid_items[0][1])[0], fallback='')) else 'imagens_convertidas'
        out_fname = resolve_output_filename(
            user_output_name,
            first_base if single_input else multi_default,
            '.pdf',
            ['imagem_convertida.pdf'] if single_input else ['imagem_convertida.pdf'],
        )
        dest_path = safe_join(output_dir, out_fname)
        convert_images_to_single_pdf([p for p, _ in valid_items], dest_path, scan_mode=scan_mode, auto_crop=auto_crop)
        return [dest_path]

    for in_path, orig_name in valid_items:
        base_name = sanitize_filename(os.path.splitext(orig_name)[0], fallback='arquivo')
        if action == 'jpg_to_pdf':
            img_base = _friendly_image_base_name(orig_name, fallback='scanner')
            out_fname = resolve_output_filename(user_output_name, img_base, '.pdf', ['imagem_convertida.pdf']) if single_input else f'{img_base}.pdf'
            dest_path = safe_join(output_dir, out_fname)
            convert_jpg_to_pdf(in_path, dest_path, scan_mode=scan_mode, auto_crop=auto_crop)
            generated_files.append(dest_path)
        elif action == 'pdf_to_jpg':
            generated_files.extend(convert_pdf_to_jpg(in_path, output_dir, base_name))
        elif action == 'pdf_to_docx':
            out_fname = resolve_output_filename(user_output_name, base_name, '.docx', ['documento_editavel.docx']) if single_input else f'{base_name}.docx'
            dest_path = safe_join(output_dir, out_fname)
            convert_pdf_to_docx(in_path, dest_path)
            generated_files.append(dest_path)
        elif action == 'pdf_to_excel':
            out_fname = resolve_output_filename(user_output_name, base_name, '.xlsx', ['tabelas_extraidas.xlsx']) if single_input else f'{base_name}.xlsx'
            dest_path = safe_join(output_dir, out_fname)
            convert_pdf_to_excel(in_path, dest_path)
            generated_files.append(dest_path)

    return generated_files
