"""Motor de Scanner de Documentos estilo CamScanner e pré-processamento OCR (100% offline via OpenCV)."""

import io
import math

import cv2
import numpy as np
from PIL import Image, ImageOps

from core.config import logger

SCAN_MODES = {'original', 'magic', 'bw'}


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    """Ordena 4 pontos no formato [top-left, top-right, bottom-right, bottom-left]."""
    pts = np.asarray(pts, dtype='float32').reshape(4, 2)
    rect = np.zeros((4, 2), dtype='float32')
    s = pts.sum(axis=1)
    diff = np.diff(pts, axis=1).reshape(-1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def _quad_angles_valid(quad: np.ndarray, min_deg: float = 55.0, max_deg: float = 125.0) -> bool:
    """Verifica se os 4 ângulos internos do quadrilátero são compatíveis com um documento em perspectiva."""
    pts = _order_quad_points(quad)
    for i in range(4):
        p_prev = pts[(i - 1) % 4]
        p_curr = pts[i]
        p_next = pts[(i + 1) % 4]
        v1 = p_prev - p_curr
        v2 = p_next - p_curr
        n1 = float(np.linalg.norm(v1))
        n2 = float(np.linalg.norm(v2))
        if n1 < 1e-3 or n2 < 1e-3:
            return False
        cos_a = float(np.clip(np.dot(v1, v2) / (n1 * n2), -1.0, 1.0))
        deg = math.degrees(math.acos(cos_a))
        if deg < min_deg or deg > max_deg:
            return False
    return True


def _quad_aspect_valid(quad: np.ndarray) -> bool:
    tl, tr, br, bl = _order_quad_points(quad)
    w = max(float(np.linalg.norm(br - bl)), float(np.linalg.norm(tr - tl)))
    h = max(float(np.linalg.norm(tr - br)), float(np.linalg.norm(tl - bl)))
    if w < 30 or h < 30:
        return False
    ratio = w / h
    return 0.30 <= ratio <= 3.30


def detect_document_quad(img_bgr: np.ndarray) -> np.ndarray | None:
    """
    Detecta com segurança os 4 cantos de um documento sobre uma superfície.
    Retorna array (4, 2) nas coordenadas da imagem original ou None se não houver borda confiável
    (trava anti-corte para nunca perder texto do documento).
    """
    if img_bgr is None or img_bgr.size == 0:
        return None
    orig_h, orig_w = img_bgr.shape[:2]
    if orig_h < 100 or orig_w < 100:
        return None

    max_dim = 800.0
    scale = min(1.0, max_dim / max(orig_h, orig_w))
    small = cv2.resize(img_bgr, (int(orig_w * scale), int(orig_h * scale)), interpolation=cv2.INTER_AREA) if scale < 1.0 else img_bgr
    sh, sw = small.shape[:2]
    img_area = float(sh * sw)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)

    # Estratégia 1: Bordas Canny + fechamento morfológico
    med = float(np.median(blur))
    low = int(max(15, 0.55 * med))
    high = int(min(240, max(low + 30, 1.35 * med)))
    edges = cv2.Canny(blur, low, high)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    edges_closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)

    # Estratégia 2: Otsu para folha clara sobre mesa escura (muito comum em fotos de celular)
    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    otsu_clean = cv2.morphologyEx(otsu, cv2.MORPH_CLOSE, kernel, iterations=2)
    otsu_clean = cv2.morphologyEx(otsu_clean, cv2.MORPH_OPEN, kernel, iterations=1)

    best_quad = None
    best_area = 0.0

    for mask in (edges_closed, otsu_clean):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:8]
        for cnt in contours:
            area = float(cv2.contourArea(cnt))
            area_ratio = area / img_area
            # Trava anti-corte: ignora objetos pequenos (<22%) e imagens já enquadradas (>96%)
            if area_ratio < 0.22 or area_ratio > 0.96:
                continue
            peri = cv2.arcLength(cnt, True)
            if peri <= 0:
                continue
            for eps in (0.02, 0.03, 0.04, 0.05):
                approx = cv2.approxPolyDP(cnt, eps * peri, True)
                if len(approx) == 4 and cv2.isContourConvex(approx):
                    pts = approx.reshape(4, 2).astype('float32')
                    if _quad_angles_valid(pts) and _quad_aspect_valid(pts):
                        if area > best_area:
                            best_area = area
                            best_quad = pts
                    break

    if best_quad is None:
        return None

    # Converte de volta para as coordenadas originais com margem de respiro de ~1% para não raspar texto de borda
    quad_orig = _order_quad_points(best_quad / scale)
    center = quad_orig.mean(axis=0)
    expanded = center + (quad_orig - center) * 1.012
    expanded[:, 0] = np.clip(expanded[:, 0], 0, orig_w - 1)
    expanded[:, 1] = np.clip(expanded[:, 1], 0, orig_h - 1)
    return expanded.astype('float32')


def warp_document(img_bgr: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """Corrige a perspectiva usando os 4 cantos do documento, deixando a folha reta e centralizada."""
    rect = _order_quad_points(quad)
    tl, tr, br, bl = rect

    width_a = float(np.linalg.norm(br - bl))
    width_b = float(np.linalg.norm(tr - tl))
    max_w = max(1, int(round(max(width_a, width_b))))

    height_a = float(np.linalg.norm(tr - br))
    height_b = float(np.linalg.norm(tl - bl))
    max_h = max(1, int(round(max(height_a, height_b))))

    dst = np.array([
        [0, 0],
        [max_w - 1, 0],
        [max_w - 1, max_h - 1],
        [0, max_h - 1],
    ], dtype='float32')

    matrix = cv2.getPerspectiveTransform(rect, dst)
    return cv2.warpPerspective(img_bgr, matrix, (max_w, max_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def deskew_image(img_bgr: np.ndarray, max_angle: float = 10.0) -> np.ndarray:
    """Corrige pequenas inclinações de texto/folha (entre 0.8° e max_angle) sem cortar conteúdo."""
    if img_bgr is None or img_bgr.size == 0:
        return img_bgr
    h, w = img_bgr.shape[:2]
    if h < 120 or w < 120:
        return img_bgr

    scale = min(1.0, 900.0 / max(h, w))
    small = cv2.resize(img_bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1.0 else img_bgr
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=80, minLineLength=max(40, int(small.shape[1] * 0.15)), maxLineGap=15)
    if lines is None or len(lines) < 3:
        return img_bgr

    angles = []
    for line in np.asarray(lines).reshape(-1, 4):
        x1, y1, x2, y2 = int(line[0]), int(line[1]), int(line[2]), int(line[3])
        dx = x2 - x1
        dy = y2 - y1
        if abs(dx) < 10:
            continue
        ang = math.degrees(math.atan2(dy, dx))
        if -max_angle <= ang <= max_angle:
            angles.append(ang)

    if len(angles) < 3:
        return img_bgr

    median_angle = float(np.median(angles))
    if abs(median_angle) < 0.8:
        return img_bgr

    center = (w / 2.0, h / 2.0)
    rot = cv2.getRotationMatrix2D(center, median_angle, 1.0)
    return cv2.warpAffine(img_bgr, rot, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _estimate_illumination_bg(channel: np.ndarray) -> np.ndarray:
    """Estima rapidamente o mapa de iluminação/sombra de fundo em escala reduzida (~15ms)."""
    h, w = channel.shape[:2]
    scale = min(1.0, 320.0 / max(h, w))
    small = cv2.resize(channel, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA) if scale < 1.0 else channel
    dilated = cv2.dilate(small, np.ones((15, 15), np.uint8))
    bg_small = cv2.medianBlur(dilated, 31)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.maximum(bg, 1)


def _unsharp_mask(img: np.ndarray, amount: float = 0.45) -> np.ndarray:
    blurred = cv2.GaussianBlur(img, (0, 0), sigmaX=1.2)
    return cv2.addWeighted(img, 1.0 + amount, blurred, -amount, 0)


def apply_scanner_filter(img_bgr: np.ndarray, mode: str = 'original') -> np.ndarray:
    """
    Aplica acabamento visual de scanner de impressora:
    - 'original': sem alteração de cores
    - 'magic': Magic Color estilo CamScanner (fundo branco limpo preservando carimbos, selos e fotos coloridas)
    - 'bw': Scanner P&B de alto contraste (fundo branco puro e texto bem nítido)
    """
    mode = (mode or 'original').strip().lower()
    if mode not in SCAN_MODES or mode == 'original':
        return img_bgr

    if mode == 'magic':
        # Normaliza apenas a luminância (canal L em LAB) pelo mapa de iluminação do papel:
        # remove sombras/amarelado deixando o papel branco sem apagar cores de carimbos ou fotos!
        lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        bg_l = _estimate_illumination_bg(l_ch).astype('float32')
        l_norm = np.clip((l_ch.astype('float32') / bg_l) * 255.0, 0, 255).astype('uint8')

        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
        l_eq = clahe.apply(l_norm)
        # Empurra fundo muito claro para branco puro preservando texto escuro e regiões coloridas
        l_boost = np.clip((l_eq.astype('float32') - 12.0) * (255.0 / 225.0), 0, 255).astype('uint8')

        # Neutraliza leve amarelado apenas no papel branco (onde L é alto e saturação é baixa)
        chroma = np.hypot(a_ch.astype('float32') - 128.0, b_ch.astype('float32') - 128.0)
        paper_mask = (l_boost > 228) & (chroma < 18.0)
        a_out = np.where(paper_mask, 128, a_ch).astype('uint8')
        b_out = np.where(paper_mask, 128, b_ch).astype('uint8')

        merged = cv2.cvtColor(cv2.merge([l_boost, a_out, b_out]), cv2.COLOR_LAB2BGR)
        return _unsharp_mask(merged, amount=0.45)

    # mode == 'bw' (Preto e Branco estilo scanner de documento)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    bg = _estimate_illumination_bg(gray).astype('float32')
    norm = np.clip((gray.astype('float32') / bg) * 255.0, 0, 255).astype('uint8')

    # Limiarização adaptativa suave combinada com texto nítido para preservar detalhes finos
    thr = cv2.adaptiveThreshold(
        norm,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        14,
    )
    # Suaviza ruído isolado sem engrossar letras
    sharpened_gray = _unsharp_mask(norm, amount=0.5)
    # Onde o limiar adaptativo diz fundo (255), deixa branco puro; onde diz traço (0), mantém tom escuro nítido
    bw_clean = np.where(thr == 255, 255, np.minimum(sharpened_gray, 110)).astype('uint8')
    return cv2.cvtColor(bw_clean, cv2.COLOR_GRAY2BGR)


def process_scanned_image(input_path: str, scan_mode: str = 'original', auto_crop: bool = False, max_side: int = 2400) -> tuple[bytes, bool]:
    """
    Processa uma foto/imagem no pipeline de Scanner (EXIF -> recorte 4 pontas opcional -> filtro -> JPEG).
    Retorna (jpeg_bytes, cropped_flag).
    """
    with Image.open(input_path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info):
            bg = Image.new('RGB', im.size, (255, 255, 255))
            rgba = im.convert('RGBA')
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        elif im.mode != 'RGB':
            im = im.convert('RGB')
        rgb = np.array(im)

    img_bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    cropped = False

    if auto_crop:
        quad = detect_document_quad(img_bgr)
        if quad is not None:
            img_bgr = warp_document(img_bgr, quad)
            cropped = True
        else:
            img_bgr = deskew_image(img_bgr, max_angle=8.0)

    # Limita resolução excessiva de câmera (ex.: 50MP) para 2400px (~280 DPI em A4) mantendo nitidez e PDF leve
    h, w = img_bgr.shape[:2]
    if max_side and max(h, w) > max_side and (scan_mode != 'original' or auto_crop):
        scale = max_side / float(max(h, w))
        img_bgr = cv2.resize(img_bgr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)

    if scan_mode != 'original':
        img_bgr = apply_scanner_filter(img_bgr, mode=scan_mode)

    quality = 85 if scan_mode == 'bw' else 92
    ok, encoded = cv2.imencode('.jpg', img_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError('Falha ao codificar imagem escaneada.')
    return encoded.tobytes(), cropped


def preprocess_for_ocr(input_path: str, output_path: str) -> bool:
    """
    Gera versão tratada de uma página para a 2ª passada de OCR:
    remove sombras, corrige leve inclinação, aumenta contraste local (CLAHE) e nitidez.
    """
    try:
        data = np.fromfile(input_path, dtype=np.uint8)
        img_bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img_bgr is None:
            return False

        # Endireita leves inclinações de fotos de celular / scanner torto
        img_bgr = deskew_image(img_bgr, max_angle=10.0)

        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        bg = _estimate_illumination_bg(gray).astype('float32')
        norm = np.clip((gray.astype('float32') / bg) * 255.0, 0, 255).astype('uint8')

        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
        enhanced = clahe.apply(norm)
        enhanced = _unsharp_mask(enhanced, amount=0.6)

        ok, enc = cv2.imencode('.png', enhanced)
        if not ok:
            return False
        enc.tofile(output_path)
        return True
    except Exception as e:
        logger.warning('Falha no pré-processamento OCR: %s', e)
        return False
