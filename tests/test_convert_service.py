"""Testes unitários do serviço core.convert_service."""

import os
import fitz

from core.convert_service import (
    _fallback_docx_to_pdf,
    _fallback_xlsx_to_pdf,
    convert_files,
    resolve_output_filename,
)


def test_resolve_output_filename_handles_placeholders_and_ext():
    assert resolve_output_filename('imagem_convertida.pdf', 'foto_rg', '.pdf', ['imagem_convertida.pdf']) == 'foto_rg.pdf'
    assert resolve_output_filename('meu_nome', 'foto_rg', '.pdf', ['imagem_convertida.pdf']) == 'meu_nome.pdf'
    assert resolve_output_filename('', 'planilha', '.xlsx', []) == 'planilha.xlsx'


def test_convert_images_to_pdf_merged_and_separate(sample_workspace):
    out_dir = sample_workspace / 'out'
    out_dir.mkdir()
    img = str(sample_workspace / 'foto.png')

    merged = convert_files('jpg_to_pdf', [(img, 'foto.png'), (img, 'foto2.png')], str(out_dir), user_output_name='album.pdf', merge_output=True)
    assert len(merged) == 1
    with fitz.open(merged[0]) as doc:
        assert len(doc) == 2

    sep = convert_files('jpg_to_pdf', [(img, 'foto.png'), (img, 'foto2.png')], str(out_dir), merge_output=False)
    assert len(sep) == 2


def test_convert_pdf_to_jpg_docx_and_excel(sample_workspace):
    out_dir = sample_workspace / 'out'
    out_dir.mkdir()
    doc2 = str(sample_workspace / 'doc2.pdf')

    jpgs = convert_files('pdf_to_jpg', [(doc2, 'doc2.pdf')], str(out_dir))
    assert len(jpgs) == 2 and all(os.path.isfile(p) for p in jpgs)

    docxs = convert_files('pdf_to_docx', [(doc2, 'doc2.pdf')], str(out_dir))
    assert len(docxs) == 1 and docxs[0].endswith('.docx') and os.path.getsize(docxs[0]) > 0

    xlsxs = convert_files('pdf_to_excel', [(doc2, 'doc2.pdf')], str(out_dir))
    assert len(xlsxs) == 1 and xlsxs[0].endswith('.xlsx') and os.path.getsize(xlsxs[0]) > 0


def test_python_fallbacks_for_docx_and_xlsx(sample_workspace):
    out_dir = sample_workspace / 'out'
    out_dir.mkdir()

    out_word = str(out_dir / 'word_fallback.pdf')
    _fallback_docx_to_pdf(str(sample_workspace / 'contrato.docx'), out_word)
    with fitz.open(out_word) as doc:
        assert len(doc) >= 1

    out_excel = str(out_dir / 'excel_fallback.pdf')
    _fallback_xlsx_to_pdf(str(sample_workspace / 'planilha.xlsx'), out_excel)
    with fitz.open(out_excel) as doc:
        assert len(doc) >= 1
