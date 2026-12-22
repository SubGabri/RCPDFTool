"""Testes de integração HTTP das rotas principais (Local, Upload e Preview)."""

import os
import zipfile
import io


def test_index_renders_token_and_neutral_branding(client, api_token):
    res = client.get('/')
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert f'content="{api_token}"' in html
    assert 'RC Despachante' not in html
    assert '/static/js/api.js' in html


def test_local_routes_end_to_end(client, auth_headers, sample_workspace):
    folder = str(sample_workspace)

    res_list = client.post('/api/list-folder', headers=auth_headers, json={'folder_path': folder})
    assert res_list.status_code == 200
    assert len(res_list.get_json()['files']) >= 6

    res_merge = client.post('/api/local-action', headers=auth_headers, json={
        'action': 'merge',
        'folder_path': folder,
        'files': ['doc1.pdf', 'doc2.pdf'],
        'output_name': 'final.pdf',
    })
    assert res_merge.status_code == 200
    assert os.path.isfile(res_merge.get_json()['output_file'])

    res_comp = client.post('/api/local-action', headers=auth_headers, json={
        'action': 'compress',
        'folder_path': folder,
        'files': ['doc1.pdf'],
        'level': 'recommended',
    })
    assert res_comp.status_code == 200
    assert len(res_comp.get_json()['results']) == 1

    res_enc = client.post('/api/local-action', headers=auth_headers, json={
        'action': 'compress',
        'folder_path': folder,
        'files': ['protegido.pdf'],
    })
    assert res_enc.status_code == 400
    assert 'senha' in res_enc.get_json()['error'].lower()


def test_upload_routes_single_and_zip_smart_download(client, auth_headers, sample_workspace):
    with open(sample_workspace / 'doc1.pdf', 'rb') as f1:
        r1 = client.post('/api/upload-temp', headers=auth_headers, data={'file': (f1, 'doc1.pdf')}, content_type='multipart/form-data')
    with open(sample_workspace / 'doc2.pdf', 'rb') as f2:
        r2 = client.post('/api/upload-temp', headers=auth_headers, data={'file': (f2, 'doc2.pdf')}, content_type='multipart/form-data')

    assert r1.status_code == 200 and r2.status_code == 200
    tf1 = r1.get_json()['temp_filename']
    tf2 = r2.get_json()['temp_filename']

    # 1 arquivo gerado -> download direto em PDF
    res_split = client.post('/api/upload-action', headers=auth_headers, data={
        'action': 'split',
        'temp_filenames': tf1,
        'original_filenames': 'doc1.pdf',
        'ranges': '1-2',
    })
    assert res_split.status_code == 200
    assert res_split.data.startswith(b'%PDF')
    assert res_split.headers.get('X-Download-Filename') == 'dividido_doc1.pdf'

    # 2 arquivos compactados -> download agrupado em ZIP
    with open(sample_workspace / 'doc1.pdf', 'rb') as f1:
        tf1b = client.post('/api/upload-temp', headers=auth_headers, data={'file': (f1, 'doc1.pdf')}, content_type='multipart/form-data').get_json()['temp_filename']
    res_zip = client.post('/api/upload-action', headers=auth_headers, data={
        'action': 'compress',
        'level': 'low',
        'temp_filenames': [tf1b, tf2],
        'original_filenames': ['doc1.pdf', 'doc2.pdf'],
    })
    assert res_zip.status_code == 200
    assert res_zip.headers.get('X-Download-Filename') == 'compactados.zip'
    with zipfile.ZipFile(io.BytesIO(res_zip.data)) as zf:
        assert len(zf.namelist()) == 2


def test_preview_routes_pages_thumbnail_304_and_estimate(client, auth_headers, api_token, sample_workspace):
    folder = str(sample_workspace)

    r_pages = client.post('/api/pdf-pages', headers=auth_headers, json={'folder_path': folder, 'filename': 'doc1.pdf'})
    assert r_pages.status_code == 200 and r_pages.get_json()['pages'] == 3

    url = f'/api/pdf-thumbnail?folder_path={folder}&filename=doc1.pdf&page=0&token={api_token}'
    r_thumb = client.get(url)
    assert r_thumb.status_code == 200 and r_thumb.data.startswith(b'\x89PNG')
    etag = r_thumb.headers['ETag']
    assert client.get(url, headers={'If-None-Match': etag}).status_code == 304

    r_est = client.post('/api/estimate-compress', headers=auth_headers, json={'mode': 'local', 'folder_path': folder, 'files': ['doc1.pdf']})
    assert r_est.status_code == 200
    assert set(r_est.get_json()['levels'].keys()) == {'extreme', 'recommended', 'low'}
