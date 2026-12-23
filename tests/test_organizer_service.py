"""Testes unitários e de integração para core.organizer_service (Chassi, Placa, vínculo cruzado e anexos)."""

import io
import json
import os
import zipfile
from urllib.parse import unquote

import fitz

from PIL import Image

from core.organizer_service import (
    analyze_pdf_identifiers,
    extract_placa_candidates,
    extract_placa_from_words,
    extract_vin_from_text_block,
    is_valid_placa,
    is_valid_vin,
    normalize_ocr_placa,
    normalize_ocr_vin,
    organize_pdfs,
)


def _make_pdf(path, text):
    with fitz.open() as d:
        pg = d.new_page()
        pg.insert_text((72, 72), text)
        d.save(str(path))
    return str(path)


def test_vin_validation_and_ocr_normalization():
    assert is_valid_vin('9BD376AJDTYC96387')
    assert not is_valid_vin('12345')
    assert not is_valid_vin('9BD376AJDTYC9638A')  # últimos 4 devem ser dígitos
    assert normalize_ocr_vin('9BD376AJDTYC9638O', has_context=True) == '9BD376AJDTYC96380'
    assert normalize_ocr_vin('GBD376AJDTYC9638O', has_context=True) == '9BD376AJDTYC96380'


def test_placa_validation_blacklist_and_ocr_normalization():
    assert is_valid_placa('ABC1234')
    assert is_valid_placa('ABC-1234')
    assert is_valid_placa('BRA2E19')
    assert not is_valid_placa('CEP1234', has_context=False)
    assert is_valid_placa('CEP1234', has_context=True)
    assert normalize_ocr_placa('AB01D2O', has_context=True) == 'ABO1D20'


def test_extract_vin_and_placa_from_text():
    vins = extract_vin_from_text_block('Dados do Veiculo\nCHASSI: 9BD 376 AJD TYC 96387\nCor: Prata')
    assert vins and vins[0][1] == '9BD376AJDTYC96387'

    placas = extract_placa_candidates('Documento CRLV\nPLACA: BRA2E19\nRENAVAM: 01234567890')
    assert placas and placas[0][1] == 'BRA2E19'


def test_organize_by_chassi_cross_link_and_fixed_attachment(tmp_path):
    p_main = _make_pdf(tmp_path / 'danfe.pdf', 'NOTA FISCAL\nCHASSI: 9BD376AJDTYC96387\nPLACA: BRA2E19\nRENAVAM: 00123456789')
    p_linked_placa = _make_pdf(tmp_path / 'guia_placa.pdf', 'GUIA DE TRANSITO\nPLACA: BRA2E19\nSem numero de chassi nesta folha')
    p_linked_ren = _make_pdf(tmp_path / 'taxa_renavam.pdf', 'TAXA DETRAN\nRENAVAM: 123456789\nQuitado')
    p_unmatched = _make_pdf(tmp_path / 'recibo_avulso.pdf', 'RECIBO GENERICO SEM DADOS VEICULARES')
    p_attach = _make_pdf(tmp_path / 'procuracao.pdf', 'PROCURACAO FIXA ANEXO FINAL')

    out_dir = tmp_path / 'out_chassi'
    report = organize_pdfs(
        file_items=[
            (p_main, 'danfe.pdf'),
            (p_linked_placa, 'guia_placa.pdf'),
            (p_linked_ren, 'taxa_renavam.pdf'),
            (p_unmatched, 'recibo_avulso.pdf'),
            (p_attach, 'procuracao.pdf'),
        ],
        output_dir=str(out_dir),
        model='chassi',
        operation_mode='group',
        fixed_attachments=[(p_attach, 'procuracao.pdf')],
        attachment_pos='after',
    )

    assert len(report['generated_files']) == 1
    assert report['cross_linked_count'] == 2
    assert report['unmatched'] == ['recibo_avulso.pdf']
    assert report['attachments_used'] == ['procuracao.pdf']

    out_pdf = out_dir / '9BD376AJDTYC96387.pdf'
    assert out_pdf.is_file()
    with fitz.open(str(out_pdf)) as doc:
        assert len(doc) == 4  # 3 documentos do veículo + 1 procuração no final
        assert 'PROCURACAO FIXA' in doc[-1].get_text('text')


def test_organize_by_placa_cross_link_and_rename_mode(tmp_path):
    p1 = _make_pdf(tmp_path / 'crlv.pdf', 'CRLV DIGITAL\nPLACA: QWE4R56\nCHASSI: 9BWZZZ377VT004251')
    p2 = _make_pdf(tmp_path / 'nota_chassi.pdf', 'NOTA DE COMPRA\nCHASSI: 9BWZZZ377VT004251\nSem placa ainda')

    out_dir = tmp_path / 'out_placa'
    report = organize_pdfs(
        file_items=[(p1, 'crlv.pdf'), (p2, 'nota_chassi.pdf')],
        output_dir=str(out_dir),
        model='placa',
        operation_mode='rename',
    )

    assert len(report['generated_files']) == 2
    assert report['cross_linked_count'] == 1
    assert (out_dir / 'QWE4R56.pdf').is_file()
    assert (out_dir / 'QWE4R56_2.pdf').is_file()


def test_organize_http_routes_local_and_upload(client, auth_headers, tmp_path):
    p1 = _make_pdf(tmp_path / 'v1.pdf', 'VEICULO 1\nCHASSI: 9BD376AJDTYC96387\nPLACA: ABC1D23')
    p2 = _make_pdf(tmp_path / 'v2.pdf', 'VEICULO 2\nCHASSI: 9BWZZZ377VT004251\nPLACA: XYZ9K88')

    # Local action
    res_local = client.post('/api/local-action', headers=auth_headers, json={
        'action': 'organize',
        'folder_path': str(tmp_path),
        'files': ['v1.pdf', 'v2.pdf'],
        'model': 'placa',
        'operation_mode': 'group',
    })
    assert res_local.status_code == 200, res_local.get_json()
    body = res_local.get_json()
    assert body['report']['generated_count'] == 2
    assert os.path.isfile(os.path.join(body['output_file'], 'ABC1D23.pdf'))
    assert os.path.isfile(os.path.join(body['output_file'], 'XYZ9K88.pdf'))

    # Upload action -> ZIP + X-Organize-Report
    with open(p1, 'rb') as f1, open(p2, 'rb') as f2:
        tf1 = client.post('/api/upload-temp', headers=auth_headers, data={'file': (f1, 'v1.pdf')}, content_type='multipart/form-data').get_json()['temp_filename']
        tf2 = client.post('/api/upload-temp', headers=auth_headers, data={'file': (f2, 'v2.pdf')}, content_type='multipart/form-data').get_json()['temp_filename']

    res_up = client.post('/api/upload-action', headers=auth_headers, data={
        'action': 'organize',
        'model': 'chassi',
        'operation_mode': 'group',
        'temp_filenames': [tf1, tf2],
        'original_filenames': ['v1.pdf', 'v2.pdf'],
    })
    assert res_up.status_code == 200
    assert res_up.headers.get('X-Download-Filename') == 'renomeados_chassi.zip'
    report_hdr = json.loads(unquote(res_up.headers['X-Organize-Report']))
    assert report_hdr['generated_count'] == 2
    with zipfile.ZipFile(io.BytesIO(res_up.data)) as zf:
        assert set(zf.namelist()) == {'9BD376AJDTYC96387.pdf', '9BWZZZ377VT004251.pdf'}


def test_upload_organize_keeps_temp_files_when_first_attempt_finds_nothing(client, auth_headers, tmp_path):
    """Se a 1ª tentativa (ex.: Por Placa) não achar nada, os arquivos temporários continuam disponíveis para tentar Por Chassi."""
    p_only_chassi = _make_pdf(tmp_path / '63510.pdf', 'NOTA FISCAL SEM PLACA\nCHASSI: 9BD376AJDTYC96387')
    with open(p_only_chassi, 'rb') as f:
        tf = client.post('/api/upload-temp', headers=auth_headers, data={'file': (f, '63510.pdf')}, content_type='multipart/form-data').get_json()['temp_filename']

    # 1ª tentativa: Por Placa -> 400 (não deve apagar o arquivo temporário)
    r_placa = client.post('/api/upload-action', headers=auth_headers, data={
        'action': 'organize',
        'model': 'placa',
        'operation_mode': 'rename',
        'temp_filenames': [tf],
        'original_filenames': ['63510.pdf'],
    })
    assert r_placa.status_code == 400

    # 2ª tentativa: muda para Por Chassi sem reenviar -> 200 e baixa o PDF renomeado
    r_chassi = client.post('/api/upload-action', headers=auth_headers, data={
        'action': 'organize',
        'model': 'chassi',
        'operation_mode': 'rename',
        'temp_filenames': [tf],
        'original_filenames': ['63510.pdf'],
    })
    assert r_chassi.status_code == 200
    assert r_chassi.data.startswith(b'%PDF')
    assert r_chassi.headers.get('X-Download-Filename') == '9BD376AJDTYC96387.pdf'


def test_extract_placa_from_words_vertical_label_and_split_tokens():
    """Rótulo 'PLACA' acima + placa separada em dois tokens ('ABC' + '1D23') abaixo."""
    words = [
        (50, 40, 110, 56, 'PLACA'),
        (52, 62, 85, 78, 'ABC'),
        (90, 62, 130, 78, '1D23'),
    ]
    cands = extract_placa_from_words(words, is_ocr=True)
    assert any(p == 'ABC1D23' for _, p in cands)


def test_hybrid_pdf_triggers_ocr_second_pass_and_180_rotation(tmp_path):
    """PDF híbrido (>350 chars texto + imagem) aciona OCR, 2ª passada OpenCV e ângulo 180°."""
    img_path = tmp_path / 'anexo_img.png'
    Image.new('RGB', (200, 120), color=(240, 240, 240)).save(str(img_path))

    pdf_path = tmp_path / 'hibrido_180.pdf'
    long_header = 'TERMO DE PROTOCOLO ELETRONICO DO PORTAL DE SERVICOS AUTOMOTIVOS. ' * 8
    with fitz.open() as d:
        pg = d.new_page()
        pg.insert_textbox(fitz.Rect(40, 40, 550, 220), long_header)
        pg.insert_image(fitz.Rect(40, 250, 400, 450), filename=str(img_path))
        d.save(str(pdf_path))

    seen_calls = []

    class DummyOCRWorker:
        def recognize(self, image_path):
            seen_calls.append(os.path.basename(image_path))
            # Simula documento difícil de cabeça para baixo: só reconhece na 2ª passada tratada em 180°
            if '_enh_' in os.path.basename(image_path) and image_path.endswith('_180.png'):
                return 'PLACA\nMER4C21', [(20, 20, 80, 36, 'PLACA'), (20, 44, 110, 60, 'MER4C21')]
            return '', []

        def close(self):
            pass

    info = analyze_pdf_identifiers(str(pdf_path), model='placa', orig_name='hibrido_180.pdf', ocr_worker=DummyOCRWorker())
    assert info['used_ocr'] is True
    assert info['placa'] == 'MER4C21'
    assert any('_enh_' in name and name.endswith('_180.png') for name in seen_calls)
