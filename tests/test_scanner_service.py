"""Testes do Modo Scanner estilo CamScanner (detecção de 4 pontas, filtros e pré-processamento OCR)."""

import io

import cv2
import fitz
import numpy as np
from PIL import Image

from core.convert_service import convert_jpg_to_pdf
from core.mobile_bridge import mobile_bridge
from core.scanner_service import (
    apply_scanner_filter,
    detect_document_quad,
    preprocess_for_ocr,
    process_scanned_image,
    warp_document,
)


def _create_tilted_page_on_dark_desk(path):
    """Simula uma foto de celular: folha clara inclinada em perspectiva sobre mesa escura + carimbo azul."""
    img = np.full((900, 700, 3), (30, 32, 38), dtype=np.uint8)
    quad_pts = np.array([[130, 120], [560, 155], [590, 770], [100, 735]], dtype=np.int32)
    cv2.fillConvexPoly(img, quad_pts, (225, 232, 240))
    # Texto escuro e carimbo azul dentro da folha
    cv2.putText(img, 'DOCUMENTO TESTE', (185, 320), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (25, 25, 25), 3)
    cv2.rectangle(img, (210, 420), (430, 500), (210, 80, 20), 4)
    cv2.imwrite(str(path), img)
    return img


def test_detect_document_quad_and_warp_perspective(tmp_path):
    photo_path = tmp_path / 'mesa_folha.jpg'
    img = _create_tilted_page_on_dark_desk(photo_path)

    quad = detect_document_quad(img)
    assert quad is not None
    assert quad.shape == (4, 2)

    warped = warp_document(img, quad)
    # Após o recorte de perspectiva, a imagem fica menor que a mesa inteira e majoritariamente clara (folha)
    assert warped.shape[0] < img.shape[0] and warped.shape[1] < img.shape[1]
    assert warped.mean() > 170


def test_anti_crop_guard_preserves_full_image_when_no_clear_border(tmp_path):
    """Trava anti-corte: documento já enquadrado em fundo branco não deve ser cortado."""
    img = np.full((800, 600, 3), 245, dtype=np.uint8)
    cv2.putText(img, 'CONTRATO INTEGRAL', (80, 120), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2)
    quad = detect_document_quad(img)
    assert quad is None

    photo_path = tmp_path / 'ja_enquadrado.jpg'
    cv2.imwrite(str(photo_path), img)
    jpeg_bytes, cropped = process_scanned_image(str(photo_path), scan_mode='magic', auto_crop=True)
    assert cropped is False
    assert jpeg_bytes.startswith(b'\xff\xd8')


def test_scanner_filters_magic_color_and_bw_and_ocr_preprocess(tmp_path):
    photo_path = tmp_path / 'sombra_doc.jpg'
    # Folha com sombra gradual e carimbo azul
    h, w = 500, 400
    grad = np.linspace(140, 235, w, dtype=np.uint8)
    base = np.tile(grad, (h, 1))
    img = cv2.merge([base, base, np.clip(base.astype(int) - 10, 0, 255).astype(np.uint8)])
    cv2.putText(img, 'PLACA ABC1D23', (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2)
    cv2.rectangle(img, (60, 280), (200, 340), (220, 60, 20), -1)  # carimbo azul em BGR
    cv2.imwrite(str(photo_path), img)

    magic = apply_scanner_filter(img, mode='magic')
    assert magic.shape == img.shape
    # Magic Color clareia o papel sombreado e mantém o canal azul > canal vermelho na área do carimbo
    stamp_patch = magic[290:330, 70:190]
    assert float(stamp_patch[:, :, 0].mean()) > float(stamp_patch[:, :, 2].mean()) + 20

    bw = apply_scanner_filter(img, mode='bw')
    assert bw.shape == img.shape
    assert float(bw.mean()) > 200  # fundo majoritariamente branco puro

    # Pré-processamento OCR gera imagem PNG limpa
    ocr_out = tmp_path / 'ocr_ready.png'
    assert preprocess_for_ocr(str(photo_path), str(ocr_out)) is True
    assert ocr_out.is_file() and ocr_out.stat().st_size > 100

    # Conversão para PDF com Modo Scanner funciona ponta a ponta
    out_pdf = tmp_path / 'escaneado.pdf'
    convert_jpg_to_pdf(str(photo_path), str(out_pdf), scan_mode='magic', auto_crop=True)
    with fitz.open(str(out_pdf)) as doc:
        assert len(doc) == 1


def test_upload_action_scanner_mode_sets_scanner_label(client, auth_headers, tmp_path):
    prev_folder = mobile_bridge.receive_folder
    prev_allow = mobile_bridge.allow_save_to_pc
    mobile_bridge.stop()
    mobile_bridge._recent.clear()
    mobile_bridge.receive_folder = str(tmp_path / 'ScannerOut')
    mobile_bridge.allow_save_to_pc = True
    try:
        res_on = client.post('/api/mobile/toggle', json={'enabled': True}, headers=auth_headers)
        assert res_on.status_code == 200
        token = mobile_bridge.token
        mobile_headers = {'X-RCPDF-Token': token}

        photo_path = tmp_path / '17980486473693264074345250402370.jpg'
        _create_tilted_page_on_dark_desk(photo_path)

        up = client.post(
            '/api/upload-temp',
            data={'file': (io.BytesIO(photo_path.read_bytes()), photo_path.name)},
            content_type='multipart/form-data',
            headers=mobile_headers,
            environ_base={'REMOTE_ADDR': '192.168.1.50'},
        )
        assert up.status_code == 200
        tf = up.get_json()['temp_filename']

        act = client.post(
            '/api/upload-action',
            data={
                'action': 'jpg_to_pdf',
                'temp_filenames': tf,
                'original_filenames': photo_path.name,
                'output_name': 'imagem_convertida.pdf',
                'merge_output': 'true',
                'scan_mode': 'magic',
                'auto_crop': 'true',
                'delivery_mode': 'save_pc',
            },
            headers=mobile_headers,
            environ_base={'REMOTE_ADDR': '192.168.1.50'},
        )
        assert act.status_code == 200
        data = act.get_json()
        assert data['saved_to_pc'] is True
        assert data['saved_files'][0].startswith('scanner_')

        st = client.get('/api/mobile/status', headers=auth_headers).get_json()
        assert st['recent_received'][0]['action'] == 'Scanner ➔ PDF'
    finally:
        mobile_bridge.stop()
        mobile_bridge._recent.clear()
        mobile_bridge.receive_folder = prev_folder
        mobile_bridge.allow_save_to_pc = prev_allow
