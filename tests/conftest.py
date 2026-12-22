"""Fixtures compartilhadas da suíte de testes do RCPDFTool."""

import os
import sys

import fitz
import openpyxl
import pytest
from docx import Document
from PIL import Image

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import app as rcpdf_app  # noqa: E402
from core.config import cleanup_temp_folder  # noqa: E402
from core.security import API_TOKEN  # noqa: E402


@pytest.fixture()
def client():
    rcpdf_app.app.config['TESTING'] = True
    with rcpdf_app.app.test_client() as c:
        yield c
    cleanup_temp_folder(max_age_seconds=0)


@pytest.fixture()
def api_token():
    return API_TOKEN


@pytest.fixture()
def auth_headers(api_token):
    return {'X-RCPDF-Token': api_token}


@pytest.fixture()
def sample_workspace(tmp_path):
    """Cria pasta temporária com PDFs válidos, PDF com senha, PNG, DOCX e XLSX."""
    pdf1 = tmp_path / 'doc1.pdf'
    pdf2 = tmp_path / 'doc2.pdf'
    pdf_base = tmp_path / 'procuracao.pdf'
    pdf_enc = tmp_path / 'protegido.pdf'
    img_png = tmp_path / 'foto.png'
    docx_file = tmp_path / 'contrato.docx'
    xlsx_file = tmp_path / 'planilha.xlsx'

    for path, title, pages in [(pdf1, 'Doc 1', 3), (pdf2, 'Doc 2', 2), (pdf_base, 'Base', 1)]:
        with fitz.open() as d:
            for i in range(pages):
                pg = d.new_page()
                pg.insert_text((72, 72), f'{title} - Pagina {i + 1}')
            d.save(str(path))

    with fitz.open() as d:
        d.new_page().insert_text((72, 72), 'Conteudo confidencial')
        d.save(str(pdf_enc), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw='1234', owner_pw='5678')

    Image.new('RGB', (120, 80), color=(30, 100, 220)).save(str(img_png))

    wdoc = Document()
    wdoc.add_heading('Documento Teste', level=1)
    wdoc.add_paragraph('Paragrafo de teste para conversao offline.')
    wdoc.save(str(docx_file))

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Dados'
    ws.append(['Cliente', 'Valor'])
    ws.append(['Maria', 150])
    wb.save(str(xlsx_file))

    return tmp_path
