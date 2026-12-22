"""Testes unitários e HTTP das proteções de segurança local."""

import io
import os
import pytest

from core.security import safe_join, sanitize_filename


def test_sanitize_filename_removes_traversal_and_invalid_chars():
    assert sanitize_filename('../../evil.pdf') == 'evil.pdf'
    assert sanitize_filename('C:\\Windows\\system32\\cmd.exe') == 'cmd.exe'
    assert sanitize_filename('relatorio: 2026*?.pdf') == 'relatorio_ 2026__.pdf'
    assert sanitize_filename('   ...  ', fallback='padrao.pdf') == 'padrao.pdf'


def test_safe_join_allows_valid_child_and_blocks_traversal(tmp_path):
    valid = safe_join(str(tmp_path), 'doc.pdf')
    assert valid == os.path.abspath(os.path.join(str(tmp_path), 'doc.pdf'))

    for bad in ['../fora.pdf', '..\\fora.pdf', 'sub/arquivo.pdf', 'C:\\Windows\\win.ini', '..', '.']:
        with pytest.raises(ValueError):
            safe_join(str(tmp_path), bad)


def test_api_blocks_missing_or_invalid_token_and_external_origin(client, auth_headers, sample_workspace):
    assert client.post('/api/list-folder', json={'folder_path': str(sample_workspace)}).status_code == 403
    assert client.post('/api/list-folder', json={'folder_path': str(sample_workspace)}, headers={'X-RCPDF-Token': 'invalido'}).status_code == 403
    assert client.post(
        '/api/list-folder',
        json={'folder_path': str(sample_workspace)},
        headers={**auth_headers, 'Origin': 'https://site-malicioso.com'},
    ).status_code == 403
    assert client.get('/api/pdf-thumbnail?temp_filename=x.pdf&page=0').status_code == 403


def test_path_traversal_blocked_on_all_file_endpoints(client, auth_headers, api_token, sample_workspace):
    folder = str(sample_workspace)
    assert client.post('/api/local-action', headers=auth_headers, json={'action': 'merge', 'folder_path': folder, 'files': ['..\\doc1.pdf']}).status_code == 400
    assert client.post('/api/upload-action', headers=auth_headers, data={'action': 'merge', 'temp_filenames': 'C:\\Windows\\win.ini'}).status_code == 400
    assert client.get(f'/api/pdf-thumbnail?temp_filename=..\\app.py&page=0&token={api_token}').status_code == 400
    assert client.get(f'/api/local-image?folder_path={folder}&filename=..\\foto.png&token={api_token}').status_code == 400
    assert client.post('/api/rotate-page', headers=auth_headers, json={'temp_filename': '..\\doc1.pdf', 'page': 0, 'rotation': 90}).status_code == 400
    assert client.post('/api/estimate-compress', headers=auth_headers, json={'mode': 'upload', 'temp_filenames': ['..\\doc1.pdf']}).status_code == 400


def test_upload_temp_rejects_disallowed_extension(client, auth_headers):
    res = client.post(
        '/api/upload-temp',
        headers=auth_headers,
        data={'file': (io.BytesIO(b'MZ'), 'payload.exe')},
        content_type='multipart/form-data',
    )
    assert res.status_code == 400
