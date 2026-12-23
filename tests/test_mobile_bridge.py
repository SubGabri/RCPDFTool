"""Testes automatizados do Modo Celular & Scanner sem Fio (QR Code, isolamento e entrega no PC)."""

import io
import json
import os
from urllib.parse import unquote

import pytest

from core.mobile_bridge import mobile_bridge


@pytest.fixture(autouse=True)
def reset_mobile_bridge(tmp_path):
    """Garante estado limpo do MobileBridge antes e depois de cada teste."""
    prev_folder = mobile_bridge.receive_folder
    prev_allow = mobile_bridge.allow_save_to_pc
    mobile_bridge.stop()
    mobile_bridge._recent.clear()
    mobile_bridge.receive_folder = str(tmp_path / 'ScannerRecebidos')
    mobile_bridge.allow_save_to_pc = True
    yield tmp_path / 'ScannerRecebidos'
    mobile_bridge.stop()
    mobile_bridge._recent.clear()
    mobile_bridge.receive_folder = prev_folder
    mobile_bridge.allow_save_to_pc = prev_allow


def _enable_mobile(client, auth_headers):
    res = client.post('/api/mobile/toggle', json={'enabled': True}, headers=auth_headers)
    assert res.status_code == 200
    data = res.get_json()
    assert data['enabled'] is True
    return data, mobile_bridge.token


def test_pwa_manifest_and_root_blocks_remote_ip(client):
    manifest_res = client.get('/manifest.json')
    assert manifest_res.status_code == 200
    manifest = manifest_res.get_json()
    assert manifest['short_name'] == 'RCPDFTool'
    assert manifest['start_url'] == '/mobile'
    assert manifest['display'] == 'standalone'

    remote_root = client.get('/', environ_base={'REMOTE_ADDR': '192.168.1.44'})
    assert remote_root.status_code == 403


def test_mobile_toggle_qr_config_and_page_access(client, auth_headers, tmp_path):
    # Enquanto desativado, /mobile rejeita acesso
    res_off = client.get('/mobile?token=qualquer')
    assert res_off.status_code == 403

    # Ativa modo celular pelo desktop local
    data, token = _enable_mobile(client, auth_headers)
    assert data['url'].endswith(f'/mobile?token={token}')
    assert data['qr_svg'].startswith('data:image/svg+xml;base64,')

    # Token errado continua bloqueado
    assert client.get('/mobile?token=errado').status_code == 403

    # Token válido abre interface em modo mobile (mesmo vindo de IP da rede Wi-Fi)
    res_ok = client.get(f'/mobile?token={token}', environ_base={'REMOTE_ADDR': '192.168.1.88'})
    assert res_ok.status_code == 200
    html = res_ok.get_data(as_text=True)
    assert 'data-mobile-mode="true"' in html
    assert 'Tirar Foto' in html

    # Configura pasta de destino e flag de salvamento
    custom_dir = str(tmp_path / 'PastaPersonalizada')
    cfg_res = client.post(
        '/api/mobile/config',
        json={'receive_folder': custom_dir, 'allow_save_to_pc': False},
        headers=auth_headers,
    )
    assert cfg_res.status_code == 200
    cfg = cfg_res.get_json()
    assert cfg['receive_folder'] == os.path.normpath(custom_dir)
    assert cfg['allow_save_to_pc'] is False

    # Desativa e confirma que o token antigo deixa de valer
    off_res = client.post('/api/mobile/toggle', json={'enabled': False}, headers=auth_headers)
    assert off_res.status_code == 200
    assert off_res.get_json()['enabled'] is False
    assert client.get(f'/mobile?token={token}').status_code == 403


def test_mobile_token_strict_security_isolation(client, auth_headers, sample_workspace):
    _, token = _enable_mobile(client, auth_headers)
    mobile_headers = {'X-RCPDF-Token': token}
    remote_env = {'REMOTE_ADDR': '192.168.1.77'}

    # Rotas de disco local e gerenciamento mobile são estritamente bloqueadas para token mobile
    assert client.post('/api/list-folder', json={'folder_path': str(sample_workspace)}, headers=mobile_headers, environ_base=remote_env).status_code == 403
    assert client.post('/api/local-action', json={'action': 'merge', 'folder_path': str(sample_workspace)}, headers=mobile_headers, environ_base=remote_env).status_code == 403
    assert client.get('/api/browse-folder', headers=mobile_headers, environ_base=remote_env).status_code == 403
    assert client.get('/api/mobile/status', headers=mobile_headers, environ_base=remote_env).status_code == 403

    # Rotas compartilhadas de preview bloqueiam acesso a folder_path / mode=local na sessão mobile
    assert client.post(
        '/api/pdf-pages',
        json={'folder_path': str(sample_workspace), 'filename': 'doc1.pdf'},
        headers=mobile_headers,
        environ_base=remote_env,
    ).status_code == 403

    assert client.get(
        f'/api/pdf-thumbnail?folder_path={sample_workspace}&filename=doc1.pdf&token={token}',
        environ_base=remote_env,
    ).status_code == 403

    assert client.post(
        '/api/estimate-compress',
        json={'mode': 'local', 'folder_path': str(sample_workspace), 'files': ['doc1.pdf']},
        headers=mobile_headers,
        environ_base=remote_env,
    ).status_code == 403

    # Mas o fluxo de upload temporário + miniatura temporária funciona normalmente
    pdf_bytes = (sample_workspace / 'doc1.pdf').read_bytes()
    up_res = client.post(
        '/api/upload-temp',
        data={'file': (io.BytesIO(pdf_bytes), 'doc1.pdf')},
        content_type='multipart/form-data',
        headers=mobile_headers,
        environ_base=remote_env,
    )
    assert up_res.status_code == 200
    temp_name = up_res.get_json()['temp_filename']

    thumb_res = client.get(
        f'/api/pdf-thumbnail?temp_filename={temp_name}&page=0&token={token}',
        environ_base=remote_env,
    )
    assert thumb_res.status_code == 200
    assert thumb_res.mimetype == 'image/png'


def test_mobile_scanner_delivery_save_pc_both_and_disabled(client, auth_headers, sample_workspace, reset_mobile_bridge):
    receive_dir = reset_mobile_bridge
    _, token = _enable_mobile(client, auth_headers)
    mobile_headers = {'X-RCPDF-Token': token}
    remote_env = {'REMOTE_ADDR': '192.168.1.90'}
    img_bytes = (sample_workspace / 'foto.png').read_bytes()

    def _upload_photo(name='scan_doc.png'):
        r = client.post(
            '/api/upload-temp',
            data={'file': (io.BytesIO(img_bytes), name)},
            content_type='multipart/form-data',
            headers=mobile_headers,
            environ_base=remote_env,
        )
        assert r.status_code == 200
        return r.get_json()['temp_filename']

    # 1) delivery_mode='save_pc' salva direto na pasta do PC sem download binário
    t1 = _upload_photo('doc_frente.png')
    res_save = client.post(
        '/api/upload-action',
        data={
            'action': 'jpg_to_pdf',
            'temp_filenames': t1,
            'original_filenames': 'doc_frente.png',
            'output_name': 'scan_cliente.pdf',
            'merge_output': 'true',
            'delivery_mode': 'save_pc',
        },
        headers=mobile_headers,
        environ_base=remote_env,
    )
    assert res_save.status_code == 200
    payload = res_save.get_json()
    assert payload['saved_to_pc'] is True
    assert payload['saved_files'] == ['scan_cliente.pdf']
    assert (receive_dir / 'scan_cliente.pdf').is_file()

    # 2) Segunda entrega com mesmo nome não sobrescreve (gera _2.pdf)
    t2 = _upload_photo('doc_verso.png')
    res_dup = client.post(
        '/api/upload-action',
        data={
            'action': 'jpg_to_pdf',
            'temp_filenames': t2,
            'original_filenames': 'doc_verso.png',
            'output_name': 'scan_cliente.pdf',
            'merge_output': 'true',
            'delivery_mode': 'save_pc',
        },
        headers=mobile_headers,
        environ_base=remote_env,
    )
    assert res_dup.status_code == 200
    assert res_dup.get_json()['saved_files'] == ['scan_cliente_2.pdf']
    assert (receive_dir / 'scan_cliente_2.pdf').is_file()

    # Histórico de recebidos no status desktop contém os arquivos salvos
    status = client.get('/api/mobile/status', headers=auth_headers).get_json()
    recent_names = [item['name'] for item in status['recent_received']]
    assert 'scan_cliente.pdf' in recent_names
    assert 'scan_cliente_2.pdf' in recent_names

    # 3) delivery_mode='both' salva no PC e retorna PDF com header X-Saved-To-PC
    t3 = _upload_photo('comprovante.png')
    res_both = client.post(
        '/api/upload-action',
        data={
            'action': 'jpg_to_pdf',
            'temp_filenames': t3,
            'original_filenames': 'comprovante.png',
            'output_name': 'comprovante_ambos.pdf',
            'merge_output': 'true',
            'delivery_mode': 'both',
        },
        headers=mobile_headers,
        environ_base=remote_env,
    )
    assert res_both.status_code == 200
    assert res_both.data.startswith(b'%PDF')
    assert (receive_dir / 'comprovante_ambos.pdf').is_file()
    saved_hdr = json.loads(unquote(res_both.headers['X-Saved-To-PC']))
    assert saved_hdr['saved_files'] == ['comprovante_ambos.pdf']

    # 4) Foto de câmera com nome numérico gigante recebe nome limpo (scanner_...) e rótulo amigável
    t_cam = _upload_photo('17980486473693264074345250402370.png')
    res_cam = client.post(
        '/api/upload-action',
        data={
            'action': 'jpg_to_pdf',
            'temp_filenames': t_cam,
            'original_filenames': '17980486473693264074345250402370.png',
            'output_name': 'imagem_convertida.pdf',
            'merge_output': 'true',
            'delivery_mode': 'save_pc',
        },
        headers=mobile_headers,
        environ_base=remote_env,
    )
    assert res_cam.status_code == 200
    cam_saved = res_cam.get_json()['saved_files'][0]
    assert cam_saved.startswith('scanner_') and cam_saved.endswith('.pdf')

    status_after_cam = client.get('/api/mobile/status', headers=auth_headers).get_json()
    assert status_after_cam['recent_received'][0]['action'] == 'Foto ➔ PDF'

    # Limpar histórico bloqueado para mobile e liberado para desktop local
    assert client.post('/api/mobile/clear-recent', headers=mobile_headers, environ_base=remote_env).status_code == 403
    clr = client.post('/api/mobile/clear-recent', headers=auth_headers)
    assert clr.status_code == 200
    assert clr.get_json()['recent_received'] == []

    # 5) Se o PC desabilitar salvamento direto, save_pc retorna 403
    client.post('/api/mobile/config', json={'allow_save_to_pc': False}, headers=auth_headers)
    t4 = _upload_photo('bloqueado.png')
    res_blocked = client.post(
        '/api/upload-action',
        data={
            'action': 'jpg_to_pdf',
            'temp_filenames': t4,
            'original_filenames': 'bloqueado.png',
            'output_name': 'nao_salvar.pdf',
            'merge_output': 'true',
            'delivery_mode': 'save_pc',
        },
        headers=mobile_headers,
        environ_base=remote_env,
    )
    assert res_blocked.status_code == 403
