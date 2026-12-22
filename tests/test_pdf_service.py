"""Testes unitários do serviço core.pdf_service."""

import os
import fitz
import pytest

from core.pdf_service import (
    batch_merge_pdfs,
    compress_pdfs,
    estimate_compression,
    get_pdf_thumbnail,
    list_compatible_files,
    merge_pdfs,
    open_pdf_checked,
    parse_ranges,
    rotate_file_page,
    split_pdf,
)


def test_parse_ranges_order_dedup_and_bounds():
    assert parse_ranges('1-3, 2, 5, 10', total_pages=5) == [0, 1, 2, 4]
    assert parse_ranges('3-1', total_pages=5) == [2, 1, 0]
    assert parse_ranges('abc, 0, 99', total_pages=3) == []


def test_open_pdf_checked_rejects_password_protected(sample_workspace):
    with pytest.raises(ValueError, match='protegido por senha'):
        open_pdf_checked(str(sample_workspace / 'protegido.pdf'))


def test_merge_and_batch_merge(sample_workspace):
    out_dir = sample_workspace / 'out'
    out_dir.mkdir()

    merged = merge_pdfs([str(sample_workspace / 'doc1.pdf'), str(sample_workspace / 'doc2.pdf')], str(out_dir / 'unido.pdf'))
    with fitz.open(merged) as doc:
        assert len(doc) == 5

    generated = batch_merge_pdfs(
        str(sample_workspace / 'procuracao.pdf'),
        [(str(sample_workspace / 'doc1.pdf'), 'doc1.pdf'), (str(sample_workspace / 'doc2.pdf'), 'doc2.pdf')],
        str(out_dir),
        base_pos='before',
    )
    assert len(generated) == 2
    with fitz.open(generated[0]) as doc:
        assert len(doc) == 4
        assert 'Base' in doc[0].get_text('text')


def test_split_and_compress_and_estimate(sample_workspace):
    out_dir = sample_workspace / 'out'
    out_dir.mkdir()

    splitted = split_pdf(str(sample_workspace / 'doc1.pdf'), '1, 3', str(out_dir / 'split.pdf'))
    with fitz.open(splitted) as doc:
        assert len(doc) == 2

    comp_res = compress_pdfs([(str(sample_workspace / 'doc1.pdf'), 'doc1.pdf')], str(out_dir), level='recommended')
    assert len(comp_res) == 1
    assert os.path.isfile(comp_res[0]['path'])

    est = estimate_compression([str(sample_workspace / 'doc1.pdf')], mode='local')
    assert set(est['levels'].keys()) == {'extreme', 'recommended', 'low'}
    assert est['file_count'] == 1


def test_rotate_and_thumbnail_etag_invalidation(sample_workspace):
    pdf_path = str(sample_workspace / 'doc2.pdf')
    img_bytes, etag1, not_mod = get_pdf_thumbnail(pdf_path, 0)
    assert not not_mod and img_bytes.startswith(b'\x89PNG')

    _, etag2, not_mod2 = get_pdf_thumbnail(pdf_path, 0, if_none_match=etag1)
    assert not_mod2 and etag2 == etag1

    rotate_file_page(pdf_path, 0, 90)
    with fitz.open(pdf_path) as doc:
        assert doc[0].rotation == 90

    img_bytes3, etag3, not_mod3 = get_pdf_thumbnail(pdf_path, 0, if_none_match=etag1)
    assert not not_mod3 and etag3 != etag1 and img_bytes3.startswith(b'\x89PNG')


def test_list_compatible_files_detects_encrypted_pdf(sample_workspace):
    files = {f['name']: f for f in list_compatible_files(str(sample_workspace))}
    assert files['doc1.pdf']['pages'] == 3
    assert files['protegido.pdf']['pages'] == 'Protegido'
    assert files['foto.png']['pages'] == '-'
