"""Motor extensível de Renomeação e Agrupamento Inteligente de PDFs (Chassi/VIN, Placa e OCR nativo Windows)."""

import os
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict

import fitz  # PyMuPDF

from core.config import logger
from core.pdf_service import open_pdf_checked
from core.scanner_service import preprocess_for_ocr
from core.security import safe_join, sanitize_filename

KNOWN_WMI_PREFIXES = (
    '9B', '93', '94', '95', '96', '97', '98', '99', '9A', '9C', '9D', '9E', '9F', '9G',
    '8A', '8B', '8C', '8D', '8E', '8F', '8G',
    'W', 'J', 'K', 'L', 'S', 'T', 'V', 'Z', 'M', 'N', 'U', 'X', 'Y',
    '1', '2', '3', '4', '5', '6', '7',
)

TRAILING_KEYWORDS = (
    'ANO', 'FAB', 'MOD', 'COR', 'COMB', 'MARCA', 'RENAVAM', 'RENAVAN',
    'MOTOR', 'SERIE', 'NOTA', 'PLACA', 'KM', 'VALOR', 'COD', 'POTENCIA',
    'CILINDRADA', 'CAP', 'PESO', 'LIQ', 'BRUTO', 'TIPO', 'ESPECIE', 'FUEL',
)

LABEL_STOPWORDS = {
    'CHASSI', 'CHASSIS', 'CHAS', 'CHASS', 'VIN', 'COD', 'CODIGO', 'NRO', 'NO',
    'NUM', 'NUMERO', 'DO', 'DA', 'DE', 'VEICULO', 'BIN', 'DOCUMENTO', 'NA',
}

PLACA_BLACKLIST_PREFIXES = {
    'CEP', 'CPF', 'CNH', 'NFE', 'NFS', 'DAN', 'PDF', 'DOC', 'PAG', 'TEL',
    'FAX', 'REF', 'COD', 'NUM', 'ART', 'INC', 'PAR', 'REG', 'SEC', 'LOT',
    'MOD', 'ANO', 'FAB', 'REN', 'VIN', 'BIN', 'CRV', 'ATP', 'DET', 'SEM',
    'NAO', 'SIM', 'SER', 'OBS', 'VAL', 'TOT', 'LIQ', 'BRU', 'PES', 'CAP',
    'MAX', 'MIN', 'DAT', 'HOR', 'DIA', 'MES', 'END', 'RUA', 'AVE', 'NUM',
    'EST', 'CID', 'BAI', 'COM', 'RES', 'CEL', 'EMA', 'SIT', 'URL', 'WWW',
    'HTTP', 'PIX', 'BCO', 'AGE', 'CTA', 'CHQ', 'BOL', 'FAT', 'DUP', 'PED',
}

CHASSI_CTX_RE = re.compile(r'(?i)\b(?:chass?[i1l]?s?(?=\b|[0-9])|vin\b)')
PLACA_CTX_RE = re.compile(
    r'(?i)\bplacas?\s*(?:do\s+ve[ií]culo|no\s+ve[ií]culo|anterior|atual|mercosul|n[º°o\.]*|nro\.?)?[\s\.\-\:\#\/º°\r\n]*([A-Za-z0-9\|\!]{3}[\s\-]?[A-Za-z0-9\|\!]{4})'
)
ASCII_TOKEN_RE = re.compile(r'^[A-Za-z0-9\)\]\$]+$')

# Registro extensível de modelos de identificação (pronto para novos critérios futuros)
ORGANIZER_MODELS = {
    'chassi': {
        'label': 'Chassi (VIN)',
        'description': 'Identifica chassi de 17 caracteres com validação WMI, OCR e vínculo por Placa/RENAVAM.',
        'output_subdir': 'Renomeados_Chassi',
    },
    'placa': {
        'label': 'Placa (Antiga / Mercosul)',
        'description': 'Identifica placas ABC1234 e ABC1D23 com OCR e vínculo cruzado por Chassi/RENAVAM.',
        'output_subdir': 'Renomeados_Placa',
    },
}


def extract_ascii_tokens(s: str) -> list[str]:
    """Extrai tokens alfanuméricos ASCII intactos, descartando palavras acentuadas."""
    return [t for t in re.findall(r'[\w\)\]\$]+', s) if ASCII_TOKEN_RE.match(t)]


def clean_noise_numbers(s: str) -> str:
    """Remove datas, horas, CPF/CNPJ e valores monetários com vírgula para não interferir na extração."""
    s = re.sub(r'\b\d{2}/\d{2}/\d{2,4}\b', ' ', s)
    s = re.sub(r'\b\d{2}:\d{2}(?::\d{2})?\b', ' ', s)
    s = re.sub(r'\b\d{2,3}\.\d{3}\.\d{3}[\/\-]\d{2,4}(?:-\d{2})?\b', ' ', s)
    s = re.sub(r'\b\d{1,3}(?:\.\d{3})*,\d{1,4}\b', ' ', s)
    return s


# ================= EXTRATOR DE CHASSI (VIN 17 CARACTERES) =================

def is_valid_vin(s: str, has_context: bool = False) -> bool:
    if not s or len(s) != 17:
        return False
    s = s.upper()
    if not re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', s):
        return False
    if not s[13:17].isdigit():
        return False
    if not (any(c.isalpha() for c in s[:3]) or s.startswith(('93', '94', '95', '96', '97', '98', '99'))):
        return False
    letters = sum(1 for c in s if c.isalpha())
    digits = sum(1 for c in s if c.isdigit())
    if letters < 2 or digits < 4:
        return False
    if sum(1 for c in s[:9] if c.isalpha()) < 2:
        return False
    if not has_context:
        non_hex_letters = sum(1 for c in s if c.isalpha() and c not in 'ABCDEF')
        if non_hex_letters == 0 and not s.startswith(('9B', '93', '94', '95', '98', '8A', '8B', 'WF', 'WB', 'WA', 'WD')):
            return False
    return True


def normalize_ocr_vin(candidate: str, has_context: bool = False, allow_ocr_fix: bool = True) -> str | None:
    if not candidate or len(candidate) != 17:
        return None
    s = candidate.upper()
    if is_valid_vin(s, has_context=has_context):
        return s
    if not allow_ocr_fix:
        return None

    trans = {
        'O': '0', 'Q': '0', 'I': '1', ')': 'J', ']': 'J', '$': 'S', '|': '1', '!': '1',
    }
    chars = [trans.get(c, c) for c in s]
    if chars[0] == 'G' and len(chars) > 1 and chars[1] in ('B', '3', '4', '5', '8'):
        chars[0] = '9'

    tail_trans = {'D': '0', 'Z': '2', 'S': '5', 'G': '6', 'B': '8', 'L': '1'}
    for idx in range(13, 17):
        if not chars[idx].isdigit() and chars[idx] in tail_trans:
            chars[idx] = tail_trans[chars[idx]]

    fixed = ''.join(chars)
    diffs = sum(1 for a, b in zip(s, fixed) if a != b)
    if diffs > 2:
        return None
    if is_valid_vin(fixed, has_context=has_context):
        return fixed
    return None


def vin_score(vin: str, priority: int, exact: bool = True) -> tuple:
    br_wmi = (
        2 if vin.startswith(('9B', '93', '94', '95', '96', '97', '98', '99', '9C', '8A', '8B', '8C', '8F', '8G'))
        else (1 if vin.startswith(KNOWN_WMI_PREFIXES) else 0)
    )
    valid_year = 1 if vin[9] not in ('0', 'U', 'Z') else 0
    last6_digits = 1 if vin[11:17].isdigit() else 0
    return (priority, 1 if exact else 0, br_wmi, valid_year, last6_digits)


def try_pair_tokens(t1: str, t2: str, has_context: bool, base_priority: int, is_ocr: bool = False) -> list[tuple[tuple, str]]:
    out = []
    t1 = re.sub(r'(?i)^(?:chass?[i1l]?s?|vin)', '', t1).upper()
    t2 = t2.upper()
    min_len = 1 if has_context else 2
    max_len = 16 if has_context else 15
    if not (min_len <= len(t1) <= max_len) or not t2:
        return out

    if not has_context and t1.isalpha() and t2.isdigit():
        return out

    def _eval(raw: str, prio: int):
        if is_valid_vin(raw, has_context=has_context):
            out.append((vin_score(raw, prio, exact=True), raw))
        elif has_context or is_ocr:
            if not has_context and t1.isalpha() and len(t1) >= 5:
                return
            v = normalize_ocr_vin(raw, has_context=has_context, allow_ocr_fix=True)
            if v and (has_context or v.startswith(('9B', '93', '94', '95', '98', '8A', '8B'))):
                out.append((vin_score(v, prio - 4, exact=False), v))

    if len(t1) + len(t2) == 17:
        _eval(t1 + t2, base_priority)
    elif len(t1) + len(t2) > 17:
        need = 17 - len(t1)
        prefix2 = t2[:need]
        rest2 = t2[need:]
        if any(rest2.startswith(kw) for kw in TRAILING_KEYWORDS) or (has_context and rest2[0].isalpha()):
            _eval(t1 + prefix2, base_priority - 2)
    return out


def extract_vin_from_text_block(text: str, is_ocr: bool = False) -> list[tuple[tuple, str]]:
    results = []
    if not text:
        return results

    text = re.sub(r'[\u00ad\u200b\u200c\u200d\ufeff]', '', text)

    # 1. Busca próxima à palavra CHASSI / CHAS: / VIN
    chassi_label_pat = re.compile(
        r'(?i)\b(?:chass?[i1l]?s?|cod\.?\s*vin\b|vin\b)\s*(?:n[º°o\.]*|nro\.?|num\.?|n[uú]mero|do\s+ve[ií]culo|no\s+ve[ií]culo|no\s+documento|na\s+bin)*[\s\.\-\:\#\/º°\r\n]*([^\r\n]{1,120}(?:\r?\n[^\r\n]{1,120}){0,10})'
    )
    for m in chassi_label_pat.finditer(text):
        snippet = clean_noise_numbers(m.group(1))
        for m_exact in re.finditer(r'(?<![A-Za-z0-9])([A-Za-z0-9\)\]\$\|\!]{17})(?![0-9])', snippet):
            raw = m_exact.group(1).upper()
            if is_valid_vin(raw, has_context=True):
                results.append((vin_score(raw, 100, exact=True), raw))
            else:
                v = normalize_ocr_vin(raw, has_context=True, allow_ocr_fix=True)
                if v:
                    results.append((vin_score(v, 96, exact=False), v))

        tokens = [t for t in extract_ascii_tokens(snippet) if t.upper() not in LABEL_STOPWORDS]
        for start_idx in range(min(3, len(tokens))):
            acc = ''
            max_span = 17 if (start_idx < len(tokens) and len(tokens[start_idx]) <= 2) else 4
            for end_idx in range(start_idx, min(start_idx + max_span, len(tokens))):
                tok = tokens[end_idx].upper()
                acc_candidate_list = [acc + tok]
                if len(acc) < 17 and len(acc + tok) > 17:
                    need = 17 - len(acc)
                    prefix = tok[:need]
                    rest = tok[need:]
                    if any(rest.startswith(kw) for kw in TRAILING_KEYWORDS) or rest[0].isalpha():
                        acc_candidate_list.insert(0, acc + prefix)
                for cand in acc_candidate_list:
                    if len(cand) == 17:
                        if is_valid_vin(cand, has_context=True):
                            results.append((vin_score(cand, 95, exact=True), cand))
                        else:
                            v = normalize_ocr_vin(cand, has_context=True, allow_ocr_fix=True)
                            if v:
                                results.append((vin_score(v, 91, exact=False), v))
                acc += tok
                if len(acc) >= 17:
                    break

        if tokens and 1 <= len(tokens[0]) <= 16:
            t_first = tokens[0].upper()
            for later_tok in tokens[1:25]:
                results.extend(try_pair_tokens(t_first, later_tok, has_context=True, base_priority=92, is_ocr=is_ocr))

    # 2. Chassi de 17 caracteres inteiriço em qualquer lugar do texto
    cleaned_text = re.sub(r'(?i)\b(?:chass?[i1l]?s?|vin)(?=[0-9A-Z])', ' ', text)
    for m in re.finditer(r'(?<![A-Za-z0-9])([A-Za-z0-9\)\]\$]{17})(?![A-Za-z0-9])', cleaned_text):
        raw = m.group(1)
        if is_valid_vin(raw, has_context=False):
            v = raw.upper()
            results.append((vin_score(v, 85, exact=True), v))
        else:
            v = normalize_ocr_vin(raw, has_context=False, allow_ocr_fix=True)
            if v and v.startswith(('9B', '93', '94', '95', '98', '8A', '8B')):
                results.append((vin_score(v, 75, exact=False), v))

    # 3. Chassi cortado na quebra de linha
    lines = [ln.strip() for ln in clean_noise_numbers(text).splitlines() if ln.strip()]
    for i in range(len(lines) - 1):
        toks1 = extract_ascii_tokens(lines[i])
        toks2 = extract_ascii_tokens(lines[i + 1])
        if not toks1 or not toks2:
            continue
        last1 = toks1[-1].upper()
        first2 = toks2[0].upper()
        has_ctx = bool(CHASSI_CTX_RE.search(lines[i]))
        results.extend(try_pair_tokens(last1, first2, has_context=has_ctx, base_priority=90 if has_ctx else 70, is_ocr=is_ocr))
        if len(toks1) == 1 and len(toks2) == 1 and len(last1) + len(first2) < 17 and i + 2 < len(lines):
            toks3 = extract_ascii_tokens(lines[i + 2])
            if toks3 and len(last1) + len(first2) + len(toks3[0]) == 17:
                cand3 = last1 + first2 + toks3[0].upper()
                if is_valid_vin(cand3, has_context=has_ctx):
                    results.append((vin_score(cand3, 82 if has_ctx else 65, exact=True), cand3))
                elif has_ctx or is_ocr:
                    v = normalize_ocr_vin(cand3, has_context=has_ctx, allow_ocr_fix=True)
                    if v and (has_ctx or v.startswith(('9B', '93', '94', '95', '98', '8A', '8B'))):
                        results.append((vin_score(v, 78 if has_ctx else 60, exact=False), v))

    # 4. Chassi separado por espaços ou hífens na mesma linha
    for ln in lines:
        has_ctx = bool(CHASSI_CTX_RE.search(ln))
        raw_toks = [t for t in extract_ascii_tokens(ln) if t.upper() not in LABEL_STOPWORDS]
        toks = [t for t in raw_toks if not (t.isalpha() and len(t) >= 2 and any(c.islower() for c in t))]
        for s_idx in range(len(toks)):
            acc = ''
            parts = 0
            for e_idx in range(s_idx, min(s_idx + 17, len(toks))):
                acc += toks[e_idx].upper()
                parts += 1
                if len(acc) == 17 and parts >= 2:
                    if is_valid_vin(acc, has_context=has_ctx):
                        if has_ctx or acc.startswith(('9B', '93', '94', '95', '98', '8A', '8B', 'W', 'J', 'K', 'L')):
                            results.append((vin_score(acc, 88 if has_ctx else 68, exact=True), acc))
                    elif is_ocr or has_ctx:
                        v = normalize_ocr_vin(acc, has_context=has_ctx, allow_ocr_fix=True)
                        if v and (has_ctx or v.startswith(('9B', '93', '94', '95', '98', '8A', '8B'))):
                            results.append((vin_score(v, 84 if has_ctx else 62, exact=False), v))
                if len(acc) >= 17:
                    break

    return results


def extract_vin_from_words(words: list[tuple], is_ocr: bool = False) -> list[tuple[tuple, str]]:
    if not words:
        return []
    results = []

    norm_words = []
    for w in words:
        x0, y0, x1, y1, txt = float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip()
        txt = re.sub(r'[\u00ad\u200b\u200c\u200d\ufeff]', '', txt)
        if txt:
            norm_words.append((x0, y0, x1, y1, max(4.0, y1 - y0), txt))
    if not norm_words:
        return []

    norm_words.sort(key=lambda w: (w[1], w[0]))

    for i, w1 in enumerate(norm_words):
        x0_1, y0_1, x1_1, y1_1, h1, txt1 = w1
        toks1 = extract_ascii_tokens(txt1)
        if not toks1:
            continue
        t1 = re.sub(r'(?i)^(?:chass?[i1l]?s?|vin)', '', toks1[-1]).upper()
        has_ctx = bool(CHASSI_CTX_RE.search(txt1))
        if not has_ctx and i > 0:
            prev_w = norm_words[i - 1]
            if abs(prev_w[1] - y0_1) <= h1 and CHASSI_CTX_RE.search(prev_w[5]):
                has_ctx = True
        if not has_ctx and re.search(r'[.,:;!?]$', txt1):
            continue
        min_l = 1 if has_ctx else 2
        max_l = 16 if has_ctx else 15
        if not (min_l <= len(t1) <= max_l):
            continue

        max_dy_mult = 3.2 if has_ctx else 2.0
        for j in range(i + 1, len(norm_words)):
            w2 = norm_words[j]
            x0_2, y0_2, x1_2, y1_2, h2, txt2 = w2
            dy = y0_2 - y0_1
            if dy > max_dy_mult * max(h1, h2):
                break
            if dy < 0.25 * min(h1, h2):
                continue
            if not (x0_1 - 28.0 * h1 <= x0_2 <= x1_1 + 2.0 * h1):
                continue
            toks2 = extract_ascii_tokens(txt2)
            if not toks2:
                continue
            t2 = toks2[0].upper()
            prio = 94 if has_ctx else 72
            results.extend(try_pair_tokens(t1, t2, has_context=has_ctx, base_priority=prio, is_ocr=is_ocr))

    rows = []
    for w in norm_words:
        placed = False
        for row in rows:
            avg_y = sum(item[1] for item in row) / len(row)
            avg_h = sum(item[4] for item in row) / len(row)
            if abs(w[1] - avg_y) <= max(3.5, 0.45 * avg_h):
                row.append(w)
                placed = True
                break
        if not placed:
            rows.append([w])

    full_rows_lines = []
    segments = []
    for row in rows:
        row.sort(key=lambda w: w[0])
        full_rows_lines.append(' '.join(x[5] for x in row))
        cur = [row[0]]
        for w in row[1:]:
            prev = cur[-1]
            gap = w[0] - prev[2]
            max_gap = max(14.0, 1.6 * prev[4])
            if gap <= max_gap:
                cur.append(w)
            else:
                segments.append({
                    'x0': cur[0][0],
                    'y0': min(x[1] for x in cur),
                    'x1': cur[-1][2],
                    'y1': max(x[3] for x in cur),
                    'h': sum(x[4] for x in cur) / len(cur),
                    'text': ' '.join(x[5] for x in cur),
                })
                cur = [w]
        segments.append({
            'x0': cur[0][0],
            'y0': min(x[1] for x in cur),
            'x1': cur[-1][2],
            'y1': max(x[3] for x in cur),
            'h': sum(x[4] for x in cur) / len(cur),
            'text': ' '.join(x[5] for x in cur),
        })

    results.extend(extract_vin_from_text_block('\n'.join(full_rows_lines), is_ocr=is_ocr))

    for i, s1 in enumerate(segments):
        col_lines = [s1['text']]
        curr_s = s1
        for _ in range(3):
            best_next = None
            best_dy = 999999.0
            for j, s2 in enumerate(segments):
                if j == i:
                    continue
                dy = s2['y0'] - curr_s['y0']
                if dy <= 0.2 * curr_s['h'] or dy > 3.2 * curr_s['h']:
                    continue
                overlap = min(curr_s['x1'], s2['x1']) - max(curr_s['x0'], s2['x0'])
                aligned_left = abs(s2['x0'] - curr_s['x0']) <= 3.5 * curr_s['h']
                if aligned_left or overlap >= -0.5 * curr_s['h']:
                    if dy < best_dy:
                        best_dy = dy
                        best_next = s2
            if best_next:
                col_lines.append(best_next['text'])
                curr_s = best_next
            else:
                break
        if len(col_lines) >= 2:
            results.extend(extract_vin_from_text_block('\n'.join(col_lines), is_ocr=is_ocr))

    return results


# ================= EXTRATOR DE PLACA (ANTIGA & MERCOSUL) =================

def is_valid_placa(s: str, has_context: bool = False) -> bool:
    if not s:
        return False
    clean = re.sub(r'[\s\-]', '', s).upper()
    if len(clean) != 7:
        return False
    if not re.fullmatch(r'[A-Z]{3}[0-9][A-Z0-9][0-9]{2}', clean):
        return False
    if not has_context and clean[:3] in PLACA_BLACKLIST_PREFIXES:
        return False
    return True


def normalize_ocr_placa(raw: str, has_context: bool = False, allow_ocr_fix: bool = True) -> str | None:
    clean = re.sub(r'[\s\-]', '', str(raw or '')).upper()
    if len(clean) != 7:
        return None
    if is_valid_placa(clean, has_context=has_context):
        return clean
    if not allow_ocr_fix:
        return None

    to_letter = {'0': 'O', '1': 'I', '5': 'S', '8': 'B', '2': 'Z', '6': 'G', '|': 'I', '!': 'I'}
    to_digit = {'O': '0', 'Q': '0', 'D': '0', 'I': '1', 'L': '1', '|': '1', '!': '1', 'Z': '2', 'S': '5', 'G': '6', 'B': '8'}

    chars = list(clean)
    for idx in (0, 1, 2):
        if not chars[idx].isalpha() and chars[idx] in to_letter:
            chars[idx] = to_letter[chars[idx]]
    for idx in (3, 5, 6):
        if not chars[idx].isdigit() and chars[idx] in to_digit:
            chars[idx] = to_digit[chars[idx]]
    if chars[4] in ('|', '!'):
        chars[4] = '1'

    fixed = ''.join(chars)
    diffs = sum(1 for a, b in zip(clean, fixed) if a != b)
    if diffs > 2:
        return None
    if is_valid_placa(fixed, has_context=has_context):
        return fixed
    return None


def extract_placa_candidates(text: str, filename: str = '', is_ocr: bool = False) -> list[tuple[tuple, str]]:
    """Extrai candidatos de placa brasileira (Antiga LLLNNNN e Mercosul LLLNLNN) ordenados por confiança."""
    results = []

    def _add(raw_val: str, prio: int, has_ctx: bool):
        clean = re.sub(r'[\s\-]', '', raw_val).upper()
        if is_valid_placa(clean, has_context=has_ctx):
            is_mercosul = 1 if clean[4].isalpha() else 0
            results.append(((prio, 1, is_mercosul), clean))
        elif has_ctx or is_ocr:
            fixed = normalize_ocr_placa(clean, has_context=has_ctx, allow_ocr_fix=True)
            if fixed:
                is_mercosul = 1 if fixed[4].isalpha() else 0
                results.append(((prio - 5, 0, is_mercosul), fixed))

    if text:
        # 1. Contexto explícito "PLACA: ABC1D23" ou "PLACA ABC-1234"
        for m in PLACA_CTX_RE.finditer(text):
            _add(m.group(1), 100, has_ctx=True)

        # 2. Placa com hífen explícito no corpo do texto (ex.: ABC-1234 ou ABC-1D23)
        for m in re.finditer(r'(?<![A-Za-z0-9])([A-Z]{3}-[0-9][A-Z0-9][0-9]{2})(?![A-Za-z0-9])', text.upper()):
            _add(m.group(1), 86, has_ctx=False)

        # 3. Placa Mercosul isolada (LLLNLNN — padrão muito específico, baixo risco de falso positivo)
        for m in re.finditer(r'(?<![A-Za-z0-9])([A-Z]{3}[0-9][A-Z][0-9]{2})(?![A-Za-z0-9])', text.upper()):
            _add(m.group(1), 82, has_ctx=False)

        # 4. Placa antiga sem hífen isolada (somente se não for prefixo de blacklist)
        for m in re.finditer(r'(?<![A-Za-z0-9])([A-Z]{3}[0-9]{4})(?![A-Za-z0-9])', text.upper()):
            _add(m.group(1), 72, has_ctx=False)

    # 5. Fallback pelo nome do arquivo (ex.: CRLV_ABC1D23.pdf ou ABC-1234.pdf)
    if filename:
        for m in re.finditer(r'(?<![A-Z0-9])([A-Z]{3}-?[0-9][A-Z0-9][0-9]{2})(?![A-Z0-9])', filename.upper()):
            _add(m.group(1), 78, has_ctx=False)

    return results


def extract_placa_from_words(words: list[tuple], is_ocr: bool = False) -> list[tuple[tuple, str]]:
    """
    Extração espacial de Placa usando coordenadas (x0, y0, x1, y1, texto).
    Captura layouts de CRLV-e/ATPV-e onde 'PLACA' fica acima do valor ou a placa vem separada em 2 tokens ('ABC' + '1D23').
    """
    if not words:
        return []

    norm_words = []
    for w in words:
        x0, y0, x1, y1, txt = float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip()
        txt = re.sub(r'[\u00ad\u200b\u200c\u200d\ufeff]', '', txt)
        if txt:
            norm_words.append((x0, y0, x1, y1, max(4.0, y1 - y0), txt))
    if not norm_words:
        return []

    norm_words.sort(key=lambda w: (w[1], w[0]))
    results = []
    placa_label_re = re.compile(r'(?i)^placas?[:\.\-\#º°]*$')

    def _try_candidate(raw_val: str, prio: int, has_ctx: bool):
        clean = re.sub(r'[\s\-]', '', raw_val).upper()
        if len(clean) != 7:
            return
        if is_valid_placa(clean, has_context=has_ctx):
            is_mercosul = 1 if clean[4].isalpha() else 0
            results.append(((prio, 1, is_mercosul), clean))
        elif has_ctx or is_ocr:
            fixed = normalize_ocr_placa(clean, has_context=has_ctx, allow_ocr_fix=True)
            if fixed:
                is_mercosul = 1 if fixed[4].isalpha() else 0
                results.append(((prio - 5, 0, is_mercosul), fixed))

    for i, w1 in enumerate(norm_words):
        x0_1, y0_1, x1_1, y1_1, h1, txt1 = w1

        # Caso A: Rótulo explícito 'PLACA' -> procura valor à direita ou 1-2 linhas abaixo alinhado na coluna
        if placa_label_re.match(txt1):
            nearby = []
            for j in range(i + 1, len(norm_words)):
                w2 = norm_words[j]
                x0_2, y0_2, x1_2, y1_2, h2, txt2 = w2
                dy = y0_2 - y0_1
                if dy > 4.2 * max(h1, h2):
                    break
                same_line = abs(dy) <= 0.7 * max(h1, h2) and x0_2 >= x0_1 - 0.5 * h1 and (x0_2 - x1_1) <= 14.0 * h1
                below_aligned = dy > 0.25 * min(h1, h2) and (x0_1 - 4.0 * h1 <= x0_2 <= x1_1 + 10.0 * h1)
                if same_line or below_aligned:
                    nearby.append(w2)

            for idx_n, wn in enumerate(nearby):
                tok = re.sub(r'[^A-Za-z0-9\|\!\-]', '', wn[5])
                if len(re.sub(r'-', '', tok)) == 7:
                    _try_candidate(tok, 98, has_ctx=True)
                elif 2 <= len(tok) <= 4 and idx_n + 1 < len(nearby):
                    wn_next = nearby[idx_n + 1]
                    if abs(wn_next[1] - wn[1]) <= 0.8 * max(wn[4], wn_next[4]):
                        tok2 = re.sub(r'[^A-Za-z0-9\|\!\-]', '', wn_next[5])
                        _try_candidate(tok + tok2, 96, has_ctx=True)

        # Caso B: Dois tokens adjacentes na mesma linha formando 7 chars ('ABC' + '1D23' ou 'ABC' + '1234')
        tok1 = re.sub(r'[^A-Za-z0-9\|\!]', '', txt1)
        if len(tok1) == 3 and i + 1 < len(norm_words):
            for j in range(i + 1, min(i + 4, len(norm_words))):
                w2 = norm_words[j]
                if abs(w2[1] - y0_1) > 0.65 * max(h1, w2[4]):
                    continue
                gap = w2[0] - x1_1
                if gap < -0.5 * h1 or gap > 3.5 * h1:
                    continue
                tok2 = re.sub(r'[^A-Za-z0-9\|\!]', '', w2[5])
                if len(tok2) == 4:
                    _try_candidate(tok1 + tok2, 80, has_ctx=False)
                    break

    return results


def extract_placas_and_renavams(text: str, filename: str = '', is_ocr: bool = False) -> tuple[list[tuple[tuple, str]], set[str], set[str]]:
    placa_cands = extract_placa_candidates(text, filename=filename, is_ocr=is_ocr)
    placas = {p for _, p in placa_cands}
    renavams = set()
    for m in re.finditer(r'(?i)renava[mn][\s\.\-\:]*0*([0-9]{8,11})\b', text or ''):
        renavams.add(m.group(1).lstrip('0') or '0')
    return placa_cands, placas, renavams


# ================= WORKER OCR NATIVO DO WINDOWS (WINRT) =================

class WindowsOCRWorker:
    PS_CODE = r'''
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Foundation.IAsyncOperation`1, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $lang = New-Object Windows.Globalization.Language("pt-BR")
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}

Write-Output "READY"
while ($true) {
    $imgPath = [Console]::In.ReadLine()
    if ($null -eq $imgPath -or $imgPath -eq "EXIT") { break }
    try {
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        foreach ($ocrLine in $result.Lines) {
            Write-Output ("L`t" + $ocrLine.Text)
            foreach ($w in $ocrLine.Words) {
                $r = $w.BoundingRect
                $x1 = $r.X + $r.Width
                $y1 = $r.Y + $r.Height
                Write-Output ("W`t" + $r.X + "`t" + $r.Y + "`t" + $x1 + "`t" + $y1 + "`t" + $w.Text)
            }
        }
        $stream.Dispose()
    } catch {
        Write-Output ("ERR`t" + $_)
    }
    Write-Output "<<<END_OCR>>>"
}
'''

    def __init__(self):
        self.proc = None

    def start(self):
        if self.proc is not None and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen(
            ['powershell', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', self.PS_CODE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        self.proc.stdout.readline()

    def recognize(self, image_path: str) -> tuple[str, list[tuple]]:
        try:
            self.start()
            self.proc.stdin.write(image_path + '\n')
            self.proc.stdin.flush()
            lines = []
            words = []
            while True:
                line = self.proc.stdout.readline()
                if not line or '<<<END_OCR>>>' in line:
                    break
                line = line.rstrip('\r\n')
                if line.startswith('L\t'):
                    lines.append(line[2:])
                elif line.startswith('W\t'):
                    parts = line.split('\t', 6)
                    if len(parts) == 6:
                        try:
                            x0 = float(parts[1].replace(',', '.'))
                            y0 = float(parts[2].replace(',', '.'))
                            x1 = float(parts[3].replace(',', '.'))
                            y1 = float(parts[4].replace(',', '.'))
                            words.append((x0, y0, x1, y1, parts[5]))
                        except ValueError:
                            pass
            return '\n'.join(lines), words
        except Exception as e:
            logger.warning('Erro no OCR WinRT: %s', e)
            return '', []

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.stdin.write('EXIT\n')
                self.proc.stdin.flush()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None


# ================= ANÁLISE DE PDF E ORQUESTRAÇÃO EM LOTE =================

def analyze_pdf_identifiers(
    pdf_path: str,
    model: str = 'chassi',
    orig_name: str = '',
    ocr_worker: WindowsOCRWorker | None = None,
) -> dict:
    """Extrai Chassi, Placa(s), RENAVAM(s) e origem (texto/OCR) de um PDF."""
    fname = orig_name or os.path.basename(pdf_path)
    vin_candidates = []
    placa_candidates = []
    all_text_parts = []
    used_ocr = False

    with open_pdf_checked(pdf_path) as doc:
        ocr_pages = []
        for page_idx, page in enumerate(doc):
            text = page.get_text('text')
            stripped_len = len(text.strip()) if text else 0
            # Inclui páginas sem texto suficiente OU páginas híbridas com imagem embutida (OCR só roda se o texto nativo não achar)
            if stripped_len < 80 or len(page.get_images()) > 0:
                ocr_pages.append((page_idx, page))
            if stripped_len > 0:
                all_text_parts.append(text)
                vin_candidates.extend(extract_vin_from_text_block(text, is_ocr=False))
                placa_candidates.extend(extract_placa_candidates(text, filename='', is_ocr=False))

            for b in page.get_text('blocks'):
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip():
                    vin_candidates.extend(extract_vin_from_text_block(b[4], is_ocr=False))

            words = page.get_text('words')
            if words:
                vin_candidates.extend(extract_vin_from_words(words, is_ocr=False))
                placa_candidates.extend(extract_placa_from_words(words, is_ocr=False))

            if page_idx >= 15:
                primary_cands = vin_candidates if model == 'chassi' else placa_candidates
                if primary_cands:
                    primary_cands.sort(key=lambda x: x[0], reverse=True)
                    if primary_cands[0][0][0] >= 100:
                        break

        primary_missing = (not vin_candidates) if model == 'chassi' else (not placa_candidates)
        if primary_missing and ocr_pages:
            used_ocr = True
            own_worker = False
            if ocr_worker is None:
                ocr_worker = WindowsOCRWorker()
                own_worker = True

            def _run_ocr_on_image(img_file_path: str) -> bool:
                ocr_text, ocr_words = ocr_worker.recognize(img_file_path)
                if ocr_text:
                    all_text_parts.append(ocr_text)
                page_vins = []
                page_placas = []
                if ocr_text:
                    page_vins.extend(extract_vin_from_text_block(ocr_text, is_ocr=True))
                    page_placas.extend(extract_placa_candidates(ocr_text, filename='', is_ocr=True))
                if ocr_words:
                    page_vins.extend(extract_vin_from_words(ocr_words, is_ocr=True))
                    page_placas.extend(extract_placa_from_words(ocr_words, is_ocr=True))
                vin_candidates.extend(page_vins)
                placa_candidates.extend(page_placas)
                return bool(page_vins) if model == 'chassi' else bool(page_placas)

            try:
                temp_dir = tempfile.gettempdir()
                # 1ª Passada: imagem crua em 300 DPI nos ângulos 0°, 90°, 270°, 180°
                # 2ª Passada (somente se a 1ª falhar): imagem tratada via OpenCV (remove sombra, CLAHE, deskew e nitidez)
                for enhanced_pass in (False, True):
                    pages_to_scan = ocr_pages[:6] if enhanced_pass else ocr_pages
                    for page_idx, page in pages_to_scan:
                        for angle in (0, 90, 270, 180):
                            mat = fitz.Matrix(300 / 72, 300 / 72).prerotate(angle)
                            pix = page.get_pixmap(matrix=mat, alpha=False)
                            raw_img = os.path.join(temp_dir, f'rcpdf_ocr_{os.getpid()}_{page_idx}_{angle}.png')
                            proc_img = os.path.join(temp_dir, f'rcpdf_ocr_enh_{os.getpid()}_{page_idx}_{angle}.png')
                            pix.save(raw_img)
                            try:
                                target_img = raw_img
                                if enhanced_pass:
                                    if preprocess_for_ocr(raw_img, proc_img):
                                        target_img = proc_img
                                    else:
                                        continue
                                if _run_ocr_on_image(target_img):
                                    break
                            finally:
                                for f_tmp in (raw_img, proc_img):
                                    try:
                                        if os.path.exists(f_tmp):
                                            os.remove(f_tmp)
                                    except OSError:
                                        pass
                        primary_now = vin_candidates if model == 'chassi' else placa_candidates
                        if primary_now:
                            primary_now.sort(key=lambda x: x[0], reverse=True)
                            if primary_now[0][0][0] >= 80:
                                break
                    primary_after_pass = vin_candidates if model == 'chassi' else placa_candidates
                    if primary_after_pass:
                        break
            finally:
                if own_worker and ocr_worker is not None:
                    ocr_worker.close()

    # Fallback pelo nome do arquivo
    if not vin_candidates:
        vin_candidates.extend(extract_vin_from_text_block(fname, is_ocr=False))
    placa_candidates.extend(extract_placa_candidates('', filename=fname, is_ocr=False))

    full_text = '\n'.join(all_text_parts)
    _, extra_placas, renavams = extract_placas_and_renavams(full_text, filename=fname, is_ocr=used_ocr)

    best_chassi = None
    if vin_candidates:
        vin_candidates.sort(key=lambda x: x[0], reverse=True)
        best_chassi = vin_candidates[0][1]

    best_placa = None
    if placa_candidates:
        placa_candidates.sort(key=lambda x: x[0], reverse=True)
        best_placa = placa_candidates[0][1]

    all_placas = {p for _, p in placa_candidates} | extra_placas
    all_chassis = {v for _, v in vin_candidates}

    return {
        'chassi': best_chassi,
        'placa': best_placa,
        'chassis': all_chassis,
        'placas': all_placas,
        'renavams': renavams,
        'used_ocr': used_ocr,
    }


def organize_pdfs(
    file_items: list[tuple[str, str]],
    output_dir: str,
    model: str = 'chassi',
    operation_mode: str = 'group',
    fixed_attachments: list[tuple[str, str]] | None = None,
    attachment_pos: str = 'after',
) -> dict:
    """
    Analisa, agrupa ou renomeia PDFs por Chassi ou Placa em alto volume.
    - file_items: lista de (file_path, display_name)
    - fixed_attachments: lista opcional de (file_path, display_name) anexados no início ou fim
    - model: 'chassi' ou 'placa'
    - operation_mode: 'group' (agrupa mesmo veículo em 1 PDF) ou 'rename' (mantém separados)
    - attachment_pos: 'after' ou 'before'
    """
    if model not in ORGANIZER_MODELS:
        raise ValueError(f'Modelo de identificação inválido: {model}')
    if operation_mode not in ('group', 'rename'):
        operation_mode = 'group'
    if attachment_pos not in ('before', 'after'):
        attachment_pos = 'after'

    valid_attachments = []
    attachment_norms = set()
    for att_path, att_name in (fixed_attachments or []):
        if att_path and os.path.isfile(att_path):
            norm = os.path.normcase(os.path.abspath(att_path))
            if norm not in attachment_norms:
                attachment_norms.add(norm)
                valid_attachments.append((att_path, att_name or os.path.basename(att_path)))

    groups = defaultdict(list)  # id -> list of dicts {path, name, source, linked_by}
    pendentes = []
    unmatched = []
    errors = []

    # Mapas para vínculo cruzado (Placa/RENAVAM -> Chassi ou Chassi/RENAVAM -> Placa)
    placa_to_id = {}
    chassi_to_id = {}
    renavam_to_id = {}

    ocr_worker = WindowsOCRWorker()
    try:
        for file_path, display_name in file_items:
            if not os.path.isfile(file_path):
                continue
            if os.path.normcase(os.path.abspath(file_path)) in attachment_norms:
                continue
            if not file_path.lower().endswith('.pdf'):
                continue

            try:
                info = analyze_pdf_identifiers(file_path, model=model, orig_name=display_name, ocr_worker=ocr_worker)
            except ValueError as e:
                errors.append({'file': display_name, 'reason': str(e)})
                continue
            except Exception as e:
                logger.warning('Erro ao analisar PDF %s: %s', display_name, e)
                errors.append({'file': display_name, 'reason': f'Erro ao ler PDF: {e}'})
                continue

            primary_id = info['chassi'] if model == 'chassi' else info['placa']
            if primary_id:
                groups[primary_id].append({
                    'path': file_path,
                    'name': display_name,
                    'source': 'OCR' if info['used_ocr'] else 'Texto',
                    'linked_by': None,
                })
                for p in info['placas']:
                    placa_to_id[p] = primary_id
                for c in info['chassis']:
                    chassi_to_id[c] = primary_id
                for r in info['renavams']:
                    renavam_to_id[r] = primary_id
            else:
                pendentes.append((file_path, display_name, info))
    finally:
        ocr_worker.close()

    # Segunda passagem: vínculo cruzado inteligente
    cross_linked_count = 0
    for file_path, display_name, info in pendentes:
        linked_id = None
        linked_reason = None

        for r in info['renavams']:
            if r in renavam_to_id:
                linked_id = renavam_to_id[r]
                linked_reason = 'RENAVAM'
                break

        if not linked_id and model == 'chassi':
            for p in info['placas']:
                if p in placa_to_id:
                    linked_id = placa_to_id[p]
                    linked_reason = f'Placa {p}'
                    break
        elif not linked_id and model == 'placa':
            for c in info['chassis']:
                if c in chassi_to_id:
                    linked_id = chassi_to_id[c]
                    linked_reason = f'Chassi {c[:8]}...'
                    break

        if linked_id:
            cross_linked_count += 1
            groups[linked_id].append({
                'path': file_path,
                'name': display_name,
                'source': 'OCR' if info['used_ocr'] else 'Texto',
                'linked_by': linked_reason,
            })
        else:
            unmatched.append(display_name)

    if not groups:
        return {
            'model': model,
            'model_label': ORGANIZER_MODELS[model]['label'],
            'operation_mode': operation_mode,
            'generated_files': [],
            'groups': [],
            'unmatched': unmatched,
            'errors': errors,
            'cross_linked_count': 0,
            'attachments_used': [name for _, name in valid_attachments],
            'output_dir': output_dir,
        }

    os.makedirs(output_dir, exist_ok=True)
    generated_files = []
    report_groups = []

    opened_attachments = []
    try:
        for att_path, att_name in valid_attachments:
            try:
                opened_attachments.append((att_name, open_pdf_checked(att_path)))
            except Exception as e:
                logger.warning('Erro ao abrir anexo fixo %s: %s', att_name, e)
                errors.append({'file': att_name, 'reason': f'Anexo fixo ignorado: {e}'})

        for identifier in sorted(groups.keys()):
            items = groups[identifier]
            safe_id = sanitize_filename(identifier, fallback='identificado')

            if operation_mode == 'rename':
                out_names = []
                for idx, item in enumerate(items, start=1):
                    fname = f'{safe_id}.pdf' if idx == 1 else f'{safe_id}_{idx}.pdf'
                    dest_path = safe_join(output_dir, fname)
                    if not opened_attachments:
                        shutil.copy2(item['path'], dest_path)
                    else:
                        with fitz.open() as out_doc, open_pdf_checked(item['path']) as src_doc:
                            if attachment_pos == 'before':
                                for _, att_doc in opened_attachments:
                                    out_doc.insert_pdf(att_doc)
                                out_doc.insert_pdf(src_doc)
                            else:
                                out_doc.insert_pdf(src_doc)
                                for _, att_doc in opened_attachments:
                                    out_doc.insert_pdf(att_doc)
                            out_doc.save(dest_path, garbage=4, deflate=True)
                    generated_files.append(dest_path)
                    out_names.append(fname)

                report_groups.append({
                    'id': identifier,
                    'outputs': out_names,
                    'files': [{'name': it['name'], 'source': it['source'], 'linked_by': it['linked_by']} for it in items],
                })
            else:
                out_fname = f'{safe_id}.pdf'
                dest_path = safe_join(output_dir, out_fname)
                if len(items) == 1 and not opened_attachments:
                    shutil.copy2(items[0]['path'], dest_path)
                else:
                    with fitz.open() as out_doc:
                        if attachment_pos == 'before':
                            for _, att_doc in opened_attachments:
                                out_doc.insert_pdf(att_doc)
                        for it in items:
                            with open_pdf_checked(it['path']) as src_doc:
                                out_doc.insert_pdf(src_doc)
                        if attachment_pos == 'after':
                            for _, att_doc in opened_attachments:
                                out_doc.insert_pdf(att_doc)
                        out_doc.save(dest_path, garbage=4, deflate=True)
                generated_files.append(dest_path)
                report_groups.append({
                    'id': identifier,
                    'outputs': [out_fname],
                    'files': [{'name': it['name'], 'source': it['source'], 'linked_by': it['linked_by']} for it in items],
                })
    finally:
        for _, att_doc in opened_attachments:
            try:
                att_doc.close()
            except Exception:
                pass

    return {
        'model': model,
        'model_label': ORGANIZER_MODELS[model]['label'],
        'operation_mode': operation_mode,
        'generated_files': generated_files,
        'groups': report_groups,
        'unmatched': unmatched,
        'errors': errors,
        'cross_linked_count': cross_linked_count,
        'attachments_used': [name for name, _ in opened_attachments],
        'output_dir': output_dir,
    }
