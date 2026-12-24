"""
Hybrid Design OCR for Catalog HLD / LLD / Topology / Deployment Diagram PDFs.

Pipeline (careful, multi-stage):
  1) Resolve media file path for design document types
  2) Native PDF text layer (PyMuPDF + pdfplumber fallback)
  3) Page render + EasyOCR when a page has thin/no text (scanned diagrams)
  4) Merge page texts, parse network-design components / links / layers / zones
  5) Persist design graph JSON + optional page preview images

Used by Service Details → Design and triggered after catalog document upload.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from typing import Any

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

DESIGN_DOC_TYPES = (
    'HLD',
    'LLD',
    'Topology',
    'Deployment Diagram',
)

# Pages with fewer printable chars than this → run OCR
_OCR_TEXT_CHAR_THRESHOLD = 90
# Max pages to OCR (cost/time control)
_MAX_OCR_PAGES = 12
# Max pages to keep as preview images
_MAX_PREVIEW_PAGES = 8
# Render scale for OCR (~144–216 dpi)
_OCR_RENDER_SCALE = 2.0
# Upscale factor for embedded diagram images before EasyOCR
_EMBEDDED_IMAGE_UPSCALE = 2
# Keywords that mean "this page has a topology figure — OCR it"
_DIAGRAM_HINT_RE = re.compile(
    r'(topology|توپولوژ|diagram|architecture|معمار|شکل\s*ذیل|شكل\s*ذيل|as\s*is|to\s*be|ipbb|wlc|aggregation)',
    re.I,
)

_easyocr_reader = None
_easyocr_lock = threading.Lock()
_extract_locks: dict[str, threading.Lock] = {}
_extract_locks_guard = threading.Lock()

# OCR optional deps (PyMuPDF / EasyOCR) — probe once, avoid log spam on OPS
_deps_probe_lock = threading.Lock()
_deps_probe: dict[str, Any] = {
    'checked': False,
    'pymupdf': False,
    'easyocr': False,
    'pillow': False,
    'missing': [],
    'logged': False,
}


def check_design_ocr_deps(*, force: bool = False) -> dict[str, Any]:
    """
    Probe OCR runtime deps once (or again if force=True).
    Returns {pymupdf, easyocr, pillow, missing, ok_pdf, ok_image}.
    """
    global _deps_probe
    with _deps_probe_lock:
        if _deps_probe['checked'] and not force:
            return dict(_deps_probe)
        missing: list[str] = []
        has_fitz = False
        has_easyocr = False
        has_pillow = False
        try:
            import fitz  # noqa: F401
            has_fitz = True
        except Exception:
            missing.append('pymupdf (import name: fitz)')
        try:
            import easyocr  # noqa: F401
            has_easyocr = True
        except Exception:
            missing.append('easyocr')
        try:
            from PIL import Image  # noqa: F401
            has_pillow = True
        except Exception:
            missing.append('Pillow')
        _deps_probe = {
            'checked': True,
            'pymupdf': has_fitz,
            'easyocr': has_easyocr,
            'pillow': has_pillow,
            'missing': missing,
            'logged': _deps_probe.get('logged', False),
            'ok_pdf': has_fitz,
            'ok_image': has_easyocr and has_pillow,
        }
        if missing and not _deps_probe['logged']:
            logger.warning(
                'Design OCR deps missing on this server: %s. '
                'Install offline pack wheels (pymupdf + easyocr) into the WF venv, then restart Waitress.',
                ', '.join(missing),
            )
            _deps_probe['logged'] = True
        return dict(_deps_probe)


def design_ocr_deps_ready_for(ext: str) -> tuple[bool, str]:
    """Return (ok, error_message) for a document extension."""
    deps = check_design_ocr_deps()
    e = (ext or '').lower()
    if e == '.pdf':
        if deps.get('pymupdf'):
            return True, ''
        return False, (
            "Missing Python package 'pymupdf' (import name: fitz). "
            "Install offline OCR wheels into C:\\NewProject\\WF then restart Waitress."
        )
    if e in ('.jpg', '.jpeg', '.png'):
        miss = []
        if not deps.get('easyocr'):
            miss.append('easyocr')
        if not deps.get('pillow'):
            miss.append('Pillow')
        if not miss:
            return True, ''
        return False, (
            f"Missing Python package(s): {', '.join(miss)}. "
            "Install offline OCR wheels into C:\\NewProject\\WF then restart Waitress."
        )
    return True, ''


def _is_missing_dep_error(message: str | None) -> bool:
    msg = (message or '').lower()
    return (
        'no module named' in msg
        or 'pymupdf' in msg
        or "import name: fitz" in msg
        or 'missing python package' in msg
    )


def _get_extract_lock(service_code: str) -> threading.Lock:
    with _extract_locks_guard:
        lock = _extract_locks.get(service_code)
        if lock is None:
            lock = threading.Lock()
            _extract_locks[service_code] = lock
        return lock


def _easyocr_model_dirs() -> list[str]:
    """Preferred offline model directories (project-local first, then user home)."""
    dirs: list[str] = []
    try:
        base = getattr(settings, 'BASE_DIR', None)
        if base:
            dirs.append(os.path.join(str(base), 'easyocr_models', 'model'))
            dirs.append(os.path.join(str(base), 'easyocr_models'))
    except Exception:
        pass
    dirs.append(os.path.join(os.path.expanduser('~'), '.EasyOCR', 'model'))
    dirs.append(os.path.join(os.path.expanduser('~'), '.EasyOCR'))
    return dirs


def get_easyocr_reader():
    """Lazy singleton EasyOCR reader (CPU)."""
    global _easyocr_reader
    if _easyocr_reader is not None:
        return _easyocr_reader
    with _easyocr_lock:
        if _easyocr_reader is not None:
            return _easyocr_reader
        import easyocr
        model_dir = None
        for d in _easyocr_model_dirs():
            if os.path.isdir(d) and (
                os.path.isfile(os.path.join(d, 'craft_mlt_25k.pth'))
                or os.path.isfile(os.path.join(d, 'english_g2.pth'))
            ):
                model_dir = d
                break
        logger.info(
            'Design OCR: loading EasyOCR reader (en)%s…',
            f' from {model_dir}' if model_dir else '',
        )
        kwargs = {'gpu': False, 'verbose': False}
        if model_dir:
            kwargs['model_storage_directory'] = model_dir
            kwargs['download_enabled'] = False
        try:
            _easyocr_reader = easyocr.Reader(['en'], **kwargs)
        except TypeError:
            # Older easyocr without download_enabled
            kwargs.pop('download_enabled', None)
            _easyocr_reader = easyocr.Reader(['en'], **kwargs)
        logger.info('Design OCR: EasyOCR ready')
        return _easyocr_reader


def _file_sha256(path: str) -> str | None:
    """Return sha256 hex, or None if the file disappeared mid-OCR."""
    try:
        h = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def resolve_catalog_document_abs_path(file_url: str) -> str | None:
    """Map media URL → absolute filesystem path under MEDIA_ROOT."""
    from .views import _catalog_document_storage_path

    rel = _catalog_document_storage_path(file_url)
    if not rel:
        return None
    abs_path = os.path.normpath(os.path.join(settings.MEDIA_ROOT, rel.replace('/', os.sep)))
    media_root = os.path.normpath(settings.MEDIA_ROOT)
    if not abs_path.startswith(media_root):
        return None
    if os.path.isfile(abs_path):
        return abs_path
    return None


def list_design_documents(service_documents: dict | None) -> list[dict]:
    """Return design-relevant docs from catalog.service_documents dict."""
    docs = service_documents if isinstance(service_documents, dict) else {}
    out = []
    for dtype in DESIGN_DOC_TYPES:
        url = docs.get(dtype)
        if not url:
            continue
        path = resolve_catalog_document_abs_path(str(url))
        out.append({
            'doc_type': dtype,
            'url': str(url),
            'path': path,
            'exists': bool(path and os.path.isfile(path)),
            'ext': (os.path.splitext(path)[1].lower() if path else ''),
        })
    return out


def _extract_text_fitz(path: str) -> tuple[list[dict], str]:
    """Per-page native text via PyMuPDF."""
    import fitz

    pages = []
    engine = 'fitz_text'
    with fitz.open(path) as doc:
        for i, page in enumerate(doc):
            text = (page.get_text('text') or '').strip()
            pages.append({
                'page': i + 1,
                'text': text,
                'char_count': len(re.sub(r'\s+', '', text)),
                'source': 'text_layer',
            })
    return pages, engine


def _extract_text_pdfplumber(path: str) -> list[dict]:
    pages = []
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for i, page in enumerate(pdf.pages):
                text = (page.extract_text() or '').strip()
                pages.append({
                    'page': i + 1,
                    'text': text,
                    'char_count': len(re.sub(r'\s+', '', text)),
                    'source': 'pdfplumber',
                })
    except Exception as exc:
        logger.warning('pdfplumber fallback failed for %s: %s', path, exc)
    return pages


def _ocr_page_image_easyocr(image_bgr_or_rgb, page_no: int, source: str = 'easyocr') -> dict:
    """Run EasyOCR on a numpy image; return page dict with spatial boxes."""
    import numpy as np

    reader = get_easyocr_reader()
    if image_bgr_or_rgb is None:
        return {'page': page_no, 'text': '', 'char_count': 0, 'source': source, 'boxes': [], 'image_size': None}
    arr = np.asarray(image_bgr_or_rgb)
    rgb = arr
    h, w = int(arr.shape[0]), int(arr.shape[1])
    try:
        results = reader.readtext(rgb, detail=1, paragraph=False)
    except Exception as exc:
        logger.warning('EasyOCR failed on page %s: %s', page_no, exc)
        return {
            'page': page_no, 'text': '', 'char_count': 0, 'source': 'easyocr_error',
            'boxes': [], 'image_size': {'width': w, 'height': h},
        }

    lines = []
    boxes = []
    for item in results or []:
        try:
            bbox, text, conf = item[0], item[1], float(item[2])
        except Exception:
            continue
        text = (text or '').strip()
        if not text or conf < 0.22:
            continue
        xs = [float(p[0]) for p in bbox]
        ys = [float(p[1]) for p in bbox]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        lines.append(text)
        boxes.append({
            'text': text,
            'confidence': round(conf, 3),
            'bbox': [[float(p[0]), float(p[1])] for p in bbox],
            'cx': (x0 + x1) / 2.0,
            'cy': (y0 + y1) / 2.0,
            'x0': x0, 'x1': x1, 'y0': y0, 'y1': y1,
            'x_norm': ((x0 + x1) / 2.0) / max(w, 1),
            'y_norm': ((y0 + y1) / 2.0) / max(h, 1),
        })
    joined = '\n'.join(lines)
    return {
        'page': page_no,
        'text': joined,
        'char_count': len(re.sub(r'\s+', '', joined)),
        'source': source,
        'boxes': boxes,
        'ocr_line_count': len(lines),
        'image_size': {'width': w, 'height': h},
    }


def _render_page_png_bytes(page, scale: float = _OCR_RENDER_SCALE) -> bytes:
    import fitz
    mat = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    return pix.tobytes('png')


def _png_bytes_to_rgb_array(png_bytes: bytes):
    from io import BytesIO
    from PIL import Image
    import numpy as np
    img = Image.open(BytesIO(png_bytes)).convert('RGB')
    return np.asarray(img)


_DIAGRAM_SCORE_TOKENS = (
    'wlc', 'ipbb', 'wag', 'hss', 'aaa', 'aggregation', 'switch',
    'ap_', 'ap ', 'internet', 'prime', 'p-gw', 'pgw',
    'nat', 'esb', 'rabbit', 'oracle', 'apex', 'nocr', 'firewall',
    'gateway', 'router', 'server', 'db', 'kafka', 'nginx',
)


def _score_diagram_ocr(ocr: dict) -> int:
    text_l = (ocr.get('text') or '').lower()
    score = len(ocr.get('boxes') or [])
    for token in _DIAGRAM_SCORE_TOKENS:
        if token in text_l:
            score += 8
    return score


def _ocr_embedded_images_on_page(doc, page, page_no: int) -> list[dict]:
    """
    OCR every large embedded raster on a page (each may be a separate topology figure).
    Returns list of OCR dicts with diagram_score / preview_png / image_index.
    """
    from io import BytesIO
    from PIL import Image
    import numpy as np

    images = page.get_images(full=True) or []
    results = []
    for img_idx, img_info in enumerate(images):
        xref = img_info[0]
        try:
            base = doc.extract_image(xref)
        except Exception:
            continue
        if not base or not base.get('image'):
            continue
        try:
            img = Image.open(BytesIO(base['image'])).convert('RGB')
        except Exception:
            continue
        # Skip tiny icons
        if img.width < 200 or img.height < 150:
            continue
        up_w = img.width * _EMBEDDED_IMAGE_UPSCALE
        up_h = img.height * _EMBEDDED_IMAGE_UPSCALE
        max_side = 4200
        scale = min(1.0, max_side / max(up_w, up_h))
        if scale < 1.0:
            up_w, up_h = int(up_w * scale), int(up_h * scale)
        img2 = img.resize((up_w, up_h), Image.Resampling.LANCZOS)
        arr = np.asarray(img2)
        ocr = _ocr_page_image_easyocr(arr, page_no, source='easyocr_embedded')
        score = _score_diagram_ocr(ocr)
        # Keep only figure-like OCR (not tiny logo text)
        if score < 3 and len(ocr.get('boxes') or []) < 3:
            continue
        preview_png = None
        try:
            buf = BytesIO()
            img.save(buf, format='PNG')
            preview_png = buf.getvalue()
        except Exception:
            preview_png = None
        ocr['preview_png'] = preview_png
        ocr['diagram_score'] = score
        ocr['image_index'] = img_idx + 1
        ocr['page'] = page_no
        results.append(ocr)
    results.sort(key=lambda r: r.get('diagram_score') or 0, reverse=True)
    return results


def extract_pdf_hybrid(path: str, run_ocr: bool = True) -> dict:
    """
    Hybrid extract for one PDF:
      - text layer every page
      - EasyOCR on embedded diagram images (priority) and thin/scanned pages
      - merge texts + keep spatial OCR boxes for topology rebuild
    """
    import fitz

    started = time.time()
    pages_text, engine = _extract_text_fitz(path)
    if not pages_text:
        pages_text = _extract_text_pdfplumber(path)
        engine = 'pdfplumber'

    deps = check_design_ocr_deps()
    if run_ocr and not deps.get('easyocr'):
        # Still extract native PDF text / preview; skip EasyOCR until wheels installed
        run_ocr = False
        logger.info(
            'Design OCR: EasyOCR not installed — PDF text-layer only for %s',
            os.path.basename(path),
        )

    ocr_pages_run = 0
    engines_used = {engine}
    merged_pages = []
    preview_pngs: list[tuple[int, bytes]] = []
    all_diagram_boxes: list[dict] = []
    diagram_groups: list[dict] = []

    with fitz.open(path) as doc:
        page_count = doc.page_count
        by_no = {p['page']: p for p in pages_text}
        for i in range(page_count):
            page_no = i + 1
            base = by_no.get(page_no) or {
                'page': page_no, 'text': '', 'char_count': 0, 'source': 'empty',
            }
            page = doc[i]
            page_images = page.get_images(full=True) or []
            text_l = (base.get('text') or '')
            has_diagram_hint = bool(_DIAGRAM_HINT_RE.search(text_l))
            need_ocr = run_ocr and (
                (base.get('char_count') or 0) < _OCR_TEXT_CHAR_THRESHOLD
                or len(page_images) > 0
                or has_diagram_hint
            )

            page_emb_list: list[dict] = []
            ocr_part = None
            png_bytes = None
            if need_ocr and ocr_pages_run < _MAX_OCR_PAGES:
                # 1) OCR each embedded figure separately (multi-graph pages)
                try:
                    if page_images:
                        page_emb_list = _ocr_embedded_images_on_page(doc, page, page_no)
                        if page_emb_list:
                            engines_used.add('easyocr_embedded')
                            ocr_part = page_emb_list[0]
                            png_bytes = ocr_part.get('preview_png')
                            for emb in page_emb_list:
                                boxes = list(emb.get('boxes') or [])
                                for b in boxes:
                                    b['page'] = page_no
                                diagram_groups.append({
                                    'page': page_no,
                                    'image_index': emb.get('image_index') or 1,
                                    'score': emb.get('diagram_score') or 0,
                                    'boxes': boxes,
                                    'text': emb.get('text') or '',
                                    'preview_png': emb.get('preview_png'),
                                    'source': 'easyocr_embedded',
                                })
                except Exception as exc:
                    logger.warning('Embedded-image OCR failed p%s: %s', page_no, exc)

                # 2) Fallback / supplement: full-page render OCR
                best_emb_boxes = max((len(e.get('boxes') or []) for e in page_emb_list), default=0)
                if ocr_part is None or (has_diagram_hint and best_emb_boxes < 4):
                    try:
                        page_png = _render_page_png_bytes(page, scale=2.2)
                        rgb = _png_bytes_to_rgb_array(page_png)
                        page_ocr = _ocr_page_image_easyocr(rgb, page_no, source='easyocr_page')
                        engines_used.add('easyocr')
                        if ocr_part is None:
                            ocr_part = page_ocr
                            png_bytes = png_bytes or page_png
                        else:
                            ocr_part['boxes'] = list(ocr_part.get('boxes') or []) + list(page_ocr.get('boxes') or [])
                            extra = (page_ocr.get('text') or '').strip()
                            if extra:
                                ocr_part['text'] = ((ocr_part.get('text') or '') + '\n' + extra).strip()
                                ocr_part['char_count'] = len(re.sub(r'\s+', '', ocr_part['text']))
                            if png_bytes is None:
                                png_bytes = page_png
                        # If no embedded figure groups, treat full-page OCR as one diagram group
                        if not page_emb_list and (page_ocr.get('boxes') or page_ocr.get('text')):
                            boxes = list(page_ocr.get('boxes') or [])
                            for b in boxes:
                                b['page'] = page_no
                            diagram_groups.append({
                                'page': page_no,
                                'image_index': 0,
                                'score': _score_diagram_ocr(page_ocr),
                                'boxes': boxes,
                                'text': page_ocr.get('text') or '',
                                'preview_png': page_png,
                                'source': 'easyocr_page',
                            })
                        ocr_pages_run += 1
                    except Exception as exc:
                        logger.warning('Design OCR page render/OCR failed p%s: %s', page_no, exc)
                        if ocr_part is not None:
                            ocr_pages_run += 1
                else:
                    ocr_pages_run += 1

            # Preview: diagram image or page render
            if png_bytes is None and (need_ocr or has_diagram_hint or page_images):
                try:
                    png_bytes = _render_page_png_bytes(page, scale=1.6)
                except Exception:
                    png_bytes = None
            if png_bytes and len(preview_pngs) < _MAX_PREVIEW_PAGES:
                preview_pngs.append((page_no, png_bytes))

            text_parts = []
            if (base.get('text') or '').strip():
                text_parts.append(base['text'].strip())
            # Append OCR text from all figures on this page
            for emb in page_emb_list:
                if (emb.get('text') or '').strip():
                    text_parts.append('[DIAGRAM OCR]\n' + emb['text'].strip())
            if ocr_part and not page_emb_list and (ocr_part.get('text') or '').strip():
                text_parts.append('[DIAGRAM OCR]\n' + ocr_part['text'].strip())

            merged_text = '\n'.join(text_parts).strip()
            sources = [base.get('source') or 'text_layer']
            if page_emb_list or ocr_part:
                sources.append('easyocr')
            boxes = []
            for emb in page_emb_list:
                boxes.extend(list(emb.get('boxes') or []))
            if not boxes and ocr_part:
                boxes = list(ocr_part.get('boxes') or [])
            for b in boxes:
                b['page'] = page_no
            all_diagram_boxes.extend(boxes)
            merged_pages.append({
                'page': page_no,
                'text': merged_text,
                'char_count': len(re.sub(r'\s+', '', merged_text)),
                'sources': sources,
                'ocr_boxes': boxes,
                'used_ocr': bool(boxes),
                'image_size': (ocr_part or {}).get('image_size'),
                'diagram_group_count': len([g for g in diagram_groups if g.get('page') == page_no]),
            })

    full_text = '\n\n'.join(
        f'--- Page {p["page"]} ---\n{p["text"]}' for p in merged_pages if p.get('text')
    )
    return {
        'pages': merged_pages,
        'full_text': full_text,
        'page_count': len(merged_pages),
        'ocr_pages_run': ocr_pages_run,
        'engines': sorted(engines_used),
        'preview_pngs': preview_pngs,
        'diagram_boxes': all_diagram_boxes,
        'diagram_groups': diagram_groups,
        'elapsed_sec': round(time.time() - started, 2),
    }


# ---------- Network design parsing (from OCR / text / spatial boxes) ----------

_IP_PATTERN = re.compile(
    r'\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d?\d)(?:/\d{1,2})?\b'
)

_NOISE_NAMES = {
    'the', 'and', 'for', 'with', 'from', 'this', 'that', 'page', 'figure',
    'table', 'section', 'document', 'service', 'network', 'design', 'high',
    'level', 'low', 'detail', 'hld', 'lld', 'architecture', 'diagram',
    'n', 'of', 'to', 'via', 'or', 'as', 'is', 'be', 'name', 'role',
    'site location', 'vm host', 'vm host name', 'vm role', 'prd/drigdr',
    'prd/dr/gdr', 'ip $', 'ip s', 'wifi', 'cisco', 'as is state', 'port',
    'servers', 'server', 'db', 'app', 'prd', 'dr', 'gdr', 'tohid', 'babaei',
    'tabriz', 'location', 'host', 'oracle',
}

# Labels that legitimately appear multiple times in one diagram
_MULTI_INSTANCE_LABELS = {
    'Aggregation Switch', 'AP_1', 'AP_2', 'AP_n', 'AP',
}

# Canonical telecom / WiFi / app-infra HLD labels (exact match after clean)
_LABEL_CANON = [
    (re.compile(r'^mci\s*aaa(\s*server)?$', re.I), 'MCI AAA Server', 'server'),
    (re.compile(r'^aaa(\s*server)?$', re.I), 'MCI AAA Server', 'server'),
    (re.compile(r'^mci\s*hss$', re.I), 'MCI HSS', 'database'),
    (re.compile(r'^hss$', re.I), 'MCI HSS', 'database'),
    (re.compile(r'^mci\s*wag$', re.I), 'MCI WAG', 'gateway'),
    (re.compile(r'^wag$', re.I), 'MCI WAG', 'gateway'),
    (re.compile(r'^mci\s*p[\-\s]?gw$', re.I), 'MCI P-GW', 'gateway'),
    (re.compile(r'^p[\-\s]?gw$', re.I), 'MCI P-GW', 'gateway'),
    (re.compile(r'^mci\s*ipbb$', re.I), 'MCI IPBB', 'cloud'),
    (re.compile(r'^ipbb$', re.I), 'MCI IPBB', 'cloud'),
    (re.compile(r'^internet$', re.I), 'Internet', 'cloud'),
    (re.compile(r'^cisco\s*prime$', re.I), 'CISCO Prime', 'management'),
    (re.compile(r'^wlc$', re.I), 'WLC', 'controller'),
    (re.compile(r'^aggregation(\s*switch)?$', re.I), 'Aggregation Switch', 'switch'),
    (re.compile(r'^switch$', re.I), 'Aggregation Switch', 'switch'),
    (re.compile(r'^ap[_\s\-]?1$', re.I), 'AP_1', 'access_point'),
    (re.compile(r'^ap[_\s\-]?2$', re.I), 'AP_2', 'access_point'),
    (re.compile(r'^ap[_\s\-]?n$', re.I), 'AP_n', 'access_point'),
    (re.compile(r'^ap$', re.I), 'AP', 'access_point'),
    # Generic application / middleware diagram labels
    (re.compile(r'^nat$', re.I), 'NAT', 'gateway'),
    (re.compile(r'^esb(\s*servers?)?$', re.I), 'ESB servers', 'server'),
    (re.compile(r'^nocr$', re.I), 'NOCR', 'application'),
    (re.compile(r'^oracle\s*db$', re.I), 'Oracle DB', 'database'),
    (re.compile(r'^(oracle\s*)?apex(\s*server)?$', re.I), 'Apex server', 'server'),
    (re.compile(r'^rabbit\s*mq$', re.I), 'RabbitMQ', 'component'),
    (re.compile(r'^kafka$', re.I), 'Kafka', 'component'),
    (re.compile(r'^redis$', re.I), 'Redis', 'database'),
    (re.compile(r'^nginx$', re.I), 'Nginx', 'proxy'),
    (re.compile(r'^haproxy$', re.I), 'HAProxy', 'load_balancer'),
    (re.compile(r'^load\s*balancer$', re.I), 'Load Balancer', 'load_balancer'),
    (re.compile(r'^firewall$', re.I), 'Firewall', 'firewall'),
]


def _clean_node_name(name: str) -> str:
    name = (name or '').strip()
    # Drop OCR punctuation noise but keep underscores (AP_1)
    name = re.sub(r'[^\w\s\-./]+', ' ', name, flags=re.UNICODE)
    name = re.sub(r'\s+', ' ', name).strip(' .,;:()[]{}"\'-_')
    return name[:64]


def _node_id(name: str) -> str:
    return re.sub(r'[^a-zA-Z0-9_-]+', '-', name.strip())[:56].strip('-').lower() or 'node'


def _infer_type_from_label(label: str) -> str:
    l = (label or '').lower()
    if l == 'nat':
        return 'gateway'
    if any(x in l for x in ('hss', 'oracle db', 'database', 'postgres', 'mysql', 'mongo', 'redis')) or l.endswith(' db') or l.endswith('-db') or re.search(r'\bdb\b', l):
        return 'database'
    if 'rabbit' in l or 'kafka' in l or 'mq' in l or 'broker' in l:
        return 'component'
    if 'firewall' in l or re.match(r'^fw\b', l):
        return 'firewall'
    if 'gateway' in l or any(x in l for x in ('wag', 'p-gw', 'pgw')):
        return 'gateway'
    if any(x in l for x in ('load balancer', 'haproxy', 'f5', 'lb ')):
        return 'load_balancer'
    if 'nginx' in l or 'proxy' in l or 'esb' in l:
        return 'proxy' if 'esb' not in l else 'server'
    if any(x in l for x in ('ipbb', 'internet', 'cloud')) or '.ir' in l or '.com' in l or '.gov' in l:
        return 'cloud'
    if 'prime' in l or 'vdi' in l or 'nms' in l:
        return 'management'
    if 'wlc' in l or 'controller' in l:
        return 'controller'
    if 'aggregation' in l or re.search(r'\bswitch\b', l):
        return 'switch'
    if re.search(r'\bap([_\s\-]?\d+|_\s*n|n)?\b', l) or re.match(r'^ap', l):
        return 'access_point'
    if 'router' in l:
        return 'router'
    if 'vlan' in l:
        return 'vlan'
    if 'aaa' in l or 'server' in l or 'apex' in l:
        return 'server'
    if re.search(r'\b(app|api|service|nocr|portal)\b', l):
        return 'application'
    return 'component'


def _canonicalize_label(text: str) -> tuple[str, str] | None:
    raw = _clean_node_name(text)
    if not raw or len(raw) < 2:
        return None
    raw_l = raw.lower().strip()
    if raw_l in _NOISE_NAMES:
        return None
    # Ports / bare numbers / IP addresses are annotations, not nodes
    if re.match(r'^port\b', raw_l) or re.match(r'^:?\d{2,5}$', raw_l):
        return None
    if _IP_PATTERN.fullmatch(raw.strip()):
        return None
    if re.match(r'^cisco\s*\d', raw, re.I) or re.match(r'^cisco$', raw, re.I) or re.match(r'^wifi$', raw, re.I):
        return None

    # Fuzzy recover from noisy / known OCR lines
    if re.search(r'\bwlc\b', raw_l) or re.search(r'wireless\s*lan\s*controller', raw_l):
        return 'WLC', 'controller'
    if re.search(r'cisco\s*prime', raw_l) and 'aggregation' not in raw_l:
        return 'CISCO Prime', 'management'
    if 'aggregation' in raw_l:
        return 'Aggregation Switch', 'switch'
    if re.search(r'\bipbb\b', raw_l):
        return 'MCI IPBB', 'cloud'
    if re.search(r'\binternet\b', raw_l):
        return 'Internet', 'cloud'
    if re.search(r'\bhss\b', raw_l) and 'aaa' not in raw_l:
        return 'MCI HSS', 'database'
    if re.search(r'\baaa\b', raw_l):
        return 'MCI AAA Server', 'server'
    if re.search(r'\bwag\b', raw_l):
        return 'MCI WAG', 'gateway'
    if re.search(r'\bp[\-\s]?gw\b', raw_l):
        return 'MCI P-GW', 'gateway'
    if re.search(r'\bnat\b', raw_l):
        return 'NAT', 'gateway'
    if re.search(r'\besb\b', raw_l):
        return 'ESB servers', 'server'
    if re.search(r'\brabbit\s*mq\b', raw_l) or raw_l.replace(' ', '') == 'rabbitmq':
        return 'RabbitMQ', 'component'
    if re.search(r'\boracle\s*db\b', raw_l) or (raw_l == 'oracle db'):
        return 'Oracle DB', 'database'
    if re.search(r'\bapex\b', raw_l):
        return 'Apex server', 'server'
    if re.search(r'\bnocr\b', raw_l):
        return 'NOCR', 'application'
    # External endpoint / FQDN-like
    if re.search(r'\b[\w-]+\.(ir|com|net|gov|org)\b', raw_l) or 'gsbservices' in raw_l or 'pgsb' in raw_l:
        label = re.sub(r'\s+', ' ', raw).strip()
        return label[:48], 'cloud'

    for rx, canon, ntype in _LABEL_CANON:
        if rx.match(raw):
            return canon, ntype

    # Keep readable device / product / hostname-like labels
    ascii_ratio = sum(1 for c in raw if ord(c) < 128) / max(len(raw), 1)
    if ascii_ratio < 0.6:
        return None
    if re.search(r'[A-Za-z]', raw) and (
        re.search(r'\b(MCI|WLC|HSS|AAA|IPBB|WAG|ESB|NAT|NOCR|Oracle|Apex|Rabbit|Kafka|DB|Server|Switch|API|GW|FW|LB)\b', raw, re.I)
        or re.match(r'^AP[_\s\-]?\w*$', raw, re.I)
        or re.match(r'^[A-Za-z][A-Za-z0-9_\-]{1,31}$', raw)  # short token like NOCR, NAT
        or re.search(r'\b(server|servers|database|gateway|firewall|proxy|cluster|service)\b', raw, re.I)
        or re.search(r'[\w-]+\.(ir|com|net|gov)', raw, re.I)
    ):
        # Avoid single generic words already in noise
        if raw_l in _NOISE_NAMES:
            return None
        return raw, _infer_type_from_label(raw)
    return None


def _merge_ocr_label_boxes(boxes: list[dict]) -> list[dict]:
    """
    Merge split OCR fragments that belong to one label, e.g. Aggregation + Switch, AP + n.
    Keeps separate spatial instances (3× Aggregation Switch, multiple AP clusters).
    """
    if not boxes:
        return []
    items = sorted(boxes, key=lambda b: (float(b.get('y_norm') or 0), float(b.get('x_norm') or 0)))
    used = set()
    merged = []

    def _xy(b):
        return float(b.get('x_norm') or 0), float(b.get('y_norm') or 0)

    for i, b in enumerate(items):
        if i in used:
            continue
        t = (b.get('text') or '').strip()
        t_l = t.lower()
        bx, by = _xy(b)
        partner = None
        partner_idx = None
        for j in range(i + 1, min(i + 12, len(items))):
            if j in used:
                continue
            o = items[j]
            ot = (o.get('text') or '').strip()
            ot_l = ot.lower()
            ox, oy = _xy(o)
            same_row = abs(oy - by) <= 0.045
            near_x = abs(ox - bx) <= 0.12
            below = 0 < (oy - by) <= 0.055 and abs(ox - bx) <= 0.08
            # Aggregation + Switch
            if t_l == 'aggregation' and ot_l == 'switch' and (same_row or below) and (near_x or below):
                partner, partner_idx = o, j
                break
            # AP + n (split tokens)
            if t_l in ('ap', 'ap_', 'ap-') and ot_l in ('n', '_n') and (same_row or below) and near_x:
                partner, partner_idx = o, j
                break
            # ESB + servers
            if t_l == 'esb' and ot_l in ('servers', 'server') and (same_row or below) and near_x:
                partner, partner_idx = o, j
                break
            # Oracle + DB
            if t_l == 'oracle' and ot_l in ('db', 'database') and (same_row or below) and near_x:
                partner, partner_idx = o, j
                break
            # Apex + server
            if t_l == 'apex' and ot_l == 'server' and (same_row or below) and near_x:
                partner, partner_idx = o, j
                break
        if partner is not None:
            used.add(i)
            used.add(partner_idx)
            if t_l == 'aggregation':
                label, ntype = 'Aggregation Switch', 'switch'
            elif t_l in ('ap', 'ap_', 'ap-'):
                label, ntype = 'AP_n', 'access_point'
            elif t_l == 'esb':
                label, ntype = 'ESB servers', 'server'
            elif t_l == 'oracle':
                label, ntype = 'Oracle DB', 'database'
            else:
                label, ntype = 'Apex server', 'server'
            px, py = _xy(partner)
            merged.append({
                'text': label,
                'label': label,
                'type': ntype,
                'confidence': min(float(b.get('confidence') or 1), float(partner.get('confidence') or 1)),
                'cx': (float(b.get('cx') or 0) + float(partner.get('cx') or 0)) / 2,
                'cy': (float(b.get('cy') or 0) + float(partner.get('cy') or 0)) / 2,
                'x_norm': (bx + px) / 2,
                'y_norm': (by + py) / 2,
                'page': b.get('page'),
            })
        else:
            used.add(i)
            # Lone fragments already consumed as partners
            if t_l in ('switch', 'servers', 'server', 'db', 'database') and t_l in _NOISE_NAMES:
                continue
            canon = _canonicalize_label(t)
            if not canon:
                continue
            label, ntype = canon
            merged.append({
                'text': label,
                'label': label,
                'type': ntype,
                'confidence': float(b.get('confidence') or 0),
                'cx': float(b.get('cx') or 0),
                'cy': float(b.get('cy') or 0),
                'x_norm': bx,
                'y_norm': by,
                'page': b.get('page'),
            })
    return merged


def _spatial_instance_id(label: str, x_norm: float | None, y_norm: float | None, index: int) -> str:
    base = _node_id(label)
    if label not in _MULTI_INSTANCE_LABELS:
        return base
    # Stable spatial bucket so left/mid/right Aggregation Switches stay distinct
    xb = int(round((x_norm or 0) * 20))
    yb = int(round((y_norm or 0) * 20))
    return f'{base}-x{xb:02d}y{yb:02d}' if index == 0 else f'{base}-{index}-x{xb:02d}'


def _dedupe_spatial_nodes(nodes: list[dict]) -> list[dict]:
    """
    Dedupe nearby duplicates; keep spatially separated instances of Aggregation/AP.
    """
    # Prefer MCI HSS over orphan HSS
    has_mci_hss = any((n.get('label') or '') == 'MCI HSS' for n in nodes)

    singles: dict[str, dict] = {}
    multis: list[dict] = []

    for n in nodes:
        label = n.get('label') or n.get('text') or ''
        if label == 'MCI HSS' and n.get('label') == 'HSS':
            continue
        if label == 'MCI HSS' and (n.get('text') or '') == 'HSS' and has_mci_hss:
            # keep only if this entry itself is the MCI-prefixed one
            pass
        if label not in _MULTI_INSTANCE_LABELS:
            nid = _node_id(label)
            # Drop bare HSS when MCI HSS exists
            if nid == 'hss' and has_mci_hss:
                continue
            if nid == 'mci-hss':
                label = 'MCI HSS'
            if nid not in singles:
                singles[nid] = {
                    'id': nid,
                    'label': label,
                    'type': n.get('type') or _infer_type_from_label(label),
                    'x_norm': n.get('x_norm'),
                    'y_norm': n.get('y_norm'),
                    'confidence': n.get('confidence') or 0,
                    'sources': list(n.get('sources') or []),
                }
            else:
                cur = singles[nid]
                n_conf = float(n.get('confidence') or 0)
                c_conf = float(cur.get('confidence') or 0)
                # Prefer higher-confidence hit; only average when nearby duplicates
                near = (
                    n.get('x_norm') is not None and cur.get('x_norm') is not None
                    and abs(float(n['x_norm']) - float(cur['x_norm'])) <= 0.12
                    and abs(float(n.get('y_norm') or 0) - float(cur.get('y_norm') or 0)) <= 0.10
                )
                if n_conf > c_conf:
                    cur['confidence'] = n_conf
                    cur['label'] = label
                    if n.get('x_norm') is not None and (not near or n_conf >= c_conf + 0.15):
                        cur['x_norm'] = n['x_norm']
                        cur['y_norm'] = n['y_norm']
                if near and n.get('x_norm') is not None and cur.get('x_norm') is not None:
                    cur['x_norm'] = (float(cur['x_norm']) + float(n['x_norm'])) / 2
                    cur['y_norm'] = (float(cur['y_norm']) + float(n.get('y_norm') or 0)) / 2
                elif cur.get('x_norm') is None and n.get('x_norm') is not None:
                    cur['x_norm'] = n['x_norm']
                    cur['y_norm'] = n['y_norm']
        else:
            multis.append(n)

    # Cluster multi-instance nodes by proximity
    clusters: list[dict] = []
    for n in sorted(multis, key=lambda x: (float(x.get('x_norm') or 0), float(x.get('y_norm') or 0))):
        label = n.get('label') or n.get('text') or ''
        xn = float(n.get('x_norm') or 0)
        yn = float(n.get('y_norm') or 0)
        placed = False
        for cl in clusters:
            if cl['label'] != label:
                continue
            if abs(cl['x_norm'] - xn) <= 0.09 and abs(cl['y_norm'] - yn) <= 0.08:
                # merge into cluster
                w = 1 + (1 if (n.get('confidence') or 0) > (cl.get('confidence') or 0) else 0)
                cl['x_norm'] = (cl['x_norm'] + xn) / 2
                cl['y_norm'] = (cl['y_norm'] + yn) / 2
                if (n.get('confidence') or 0) > (cl.get('confidence') or 0):
                    cl['confidence'] = n.get('confidence')
                placed = True
                break
        if not placed:
            clusters.append({
                'label': label,
                'type': n.get('type') or _infer_type_from_label(label),
                'x_norm': xn,
                'y_norm': yn,
                'confidence': n.get('confidence') or 0,
                'sources': list(n.get('sources') or []),
            })

    # Assign stable ids left-to-right per label
    by_label: dict[str, list[dict]] = {}
    for cl in clusters:
        by_label.setdefault(cl['label'], []).append(cl)
    multi_out = []
    for label, group in by_label.items():
        group.sort(key=lambda c: (c['x_norm'], c['y_norm']))
        for idx, cl in enumerate(group):
            nid = _spatial_instance_id(label, cl['x_norm'], cl['y_norm'], idx)
            # Prefer readable sequential ids for common cases
            if label == 'Aggregation Switch':
                nid = f'aggregation-switch-{idx + 1}'
            elif label.startswith('AP'):
                nid = f'{_node_id(label)}-{idx + 1}'
            multi_out.append({
                'id': nid,
                'label': label,
                'type': cl['type'],
                'x_norm': cl['x_norm'],
                'y_norm': cl['y_norm'],
                'confidence': cl.get('confidence') or 0,
                'sources': cl.get('sources') or [],
            })

    return list(singles.values()) + multi_out


def _spatial_edges(nodes: list[dict]) -> list[dict]:
    """Connect nodes with domain topology rules + spatial nearest-neighbor fallback."""
    if len(nodes) < 2:
        return []
    positioned = [n for n in nodes if n.get('y_norm') is not None and n.get('x_norm') is not None]
    edges = []
    edge_keys = set()

    def add_edge(a: dict, b: dict, how: str):
        key = tuple(sorted((a['id'], b['id'])))
        if key in edge_keys or a['id'] == b['id']:
            return
        edge_keys.add(key)
        edges.append({
            'from': a['id'],
            'to': b['id'],
            'label': '',
            'evidence': how,
        })

    by_id = {n['id']: n for n in nodes}
    by_label: dict[str, list[dict]] = {}
    for n in nodes:
        by_label.setdefault((n.get('label') or '').strip(), []).append(n)

    def one(label: str):
        xs = by_label.get(label) or []
        return xs[0] if xs else None

    # Core HLD topology patterns (WiFi + app/middleware)
    core_pairs = [
        ('MCI HSS', 'MCI AAA Server'),
        ('MCI AAA Server', 'MCI WAG'),
        ('MCI WAG', 'MCI P-GW'),
        ('MCI P-GW', 'Internet'),
        ('MCI WAG', 'MCI IPBB'),
        ('CISCO Prime', 'MCI IPBB'),
        ('MCI IPBB', 'WLC'),
        ('ESB servers', 'NAT'),
        ('ESB servers', 'NOCR'),
        ('NAT', 'NOCR'),
        ('NOCR', 'RabbitMQ'),
        ('NOCR', 'Oracle DB'),
        ('NOCR', 'Apex server'),
        ('Oracle DB', 'Apex server'),
        ('RabbitMQ', 'Oracle DB'),
    ]
    for la, lb in core_pairs:
        a, b = one(la), one(lb)
        if a and b:
            add_edge(a, b, 'domain_rule')
    # Link external endpoints (cloud FQDNs) to nearest app node
    apps = [n for n in nodes if n.get('type') in ('application', 'server', 'gateway') and n.get('x_norm') is not None]
    for n in nodes:
        if n.get('type') != 'cloud' or n.get('x_norm') is None:
            continue
        if (n.get('label') or '') in ('Internet', 'MCI IPBB'):
            continue
        if not apps:
            continue
        nearest = min(apps, key=lambda a: abs(a['x_norm'] - n['x_norm']) + abs((a.get('y_norm') or 0) - (n.get('y_norm') or 0)))
        add_edge(nearest, n, 'domain_external')

    wlc = one('WLC')
    aggs = sorted(
        [n for n in nodes if n.get('type') == 'switch' or (n.get('label') or '') == 'Aggregation Switch'],
        key=lambda n: float(n.get('x_norm') or 0),
    )
    aps = [n for n in nodes if n.get('type') == 'access_point']
    if wlc:
        for ag in aggs:
            add_edge(wlc, ag, 'domain_wlc_agg')

    # Each AP column → matching Aggregation Switch (left-to-right equal partitions)
    usable_aggs = [
        ag for ag in aggs
        if ag.get('x_norm') is not None and ag.get('y_norm') is not None
    ]
    usable_aps = [
        ap for ap in aps
        if ap.get('x_norm') is not None and ap.get('y_norm') is not None
        and usable_aggs and ap['y_norm'] > min(ag['y_norm'] for ag in usable_aggs)
    ]
    if usable_aggs and usable_aps:
        usable_aggs = sorted(usable_aggs, key=lambda ag: float(ag['x_norm']))
        sorted_aps = sorted(usable_aps, key=lambda ap: float(ap['x_norm']))
        n_ag = len(usable_aggs)
        # Split sorted APs into n_ag contiguous columns (handles AP_1..AP_n fan-out)
        for i, ag in enumerate(usable_aggs):
            start = int(round(i * len(sorted_aps) / n_ag))
            end = int(round((i + 1) * len(sorted_aps) / n_ag))
            for ap in sorted_aps[start:end]:
                add_edge(ag, ap, 'domain_agg_ap')

    # Light spatial fill-in for remaining gaps (avoid messy cross-links)
    if len(positioned) >= 2:
        positioned.sort(key=lambda n: (n['y_norm'], n['x_norm']))
        rows: list[list[dict]] = []
        for n in positioned:
            if not rows:
                rows.append([n])
                continue
            if abs(n['y_norm'] - rows[-1][0]['y_norm']) <= 0.07:
                rows[-1].append(n)
            else:
                rows.append([n])
        for i in range(len(rows) - 1):
            upper, lower = rows[i], rows[i + 1]
            # Skip AP row spatial fan-in (already handled)
            if all(n.get('type') == 'access_point' for n in lower):
                continue
            for lo in lower:
                if lo.get('type') == 'access_point':
                    continue
                best = min(upper, key=lambda u: abs(u['x_norm'] - lo['x_norm']))
                if abs(best['x_norm'] - lo['x_norm']) <= 0.22:
                    # Don't override core already connected
                    if lo.get('type') in ('switch', 'access_point') and best.get('type') == 'controller':
                        continue
                    add_edge(best, lo, 'spatial_vertical')

    return edges


def _narrative_nodes_and_edges(text: str, source_doc_type: str = '') -> tuple[list[dict], list[dict]]:
    """Pull topology facts from HLD prose (FA/EN), e.g. WAG↔AAA/HSS, IPBB, Aggregation, AP."""
    nodes = []
    edges = []
    t = text or ''
    tl = t.lower()

    def ensure(label, ntype):
        nodes.append({
            'id': _node_id(label), 'label': label, 'type': ntype,
            'sources': [source_doc_type] if source_doc_type else [],
            'x_norm': None, 'y_norm': None,
        })

    checks = [
        (r'\bhss\b|اچ\s*اس\s*اس', 'MCI HSS', 'database'),
        (r'\baaa\b', 'MCI AAA Server', 'server'),
        (r'\bwag\b|access\s+gateway', 'MCI WAG', 'gateway'),
        (r'\bp[\-\s]?gw\b', 'MCI P-GW', 'gateway'),
        (r'\bipbb\b|\bipbh\b', 'MCI IPBB', 'cloud'),
        (r'\bwlc\b|کنترلر|كنترلر', 'WLC', 'controller'),
        (r'cisco\s*prime|سیسکو\s*پرایم|سيسكو\s*prime', 'CISCO Prime', 'management'),
        (r'internet|اینترنت|اينترنت', 'Internet', 'cloud'),
        (r'aggregation|سوییچ\s*تجمیع|سوييچ\s*تجميع', 'Aggregation Switch', 'switch'),
        (r'access\s*point|اکسس\s*پوینت|اكسس\s*پوينت|\bap\b', 'AP_n', 'access_point'),
        (r'\bnat\b', 'NAT', 'gateway'),
        (r'\besb\b', 'ESB servers', 'server'),
        (r'\bnocr\b', 'NOCR', 'application'),
        (r'oracle\s*db|\boracle\b', 'Oracle DB', 'database'),
        (r'\bapex\b', 'Apex server', 'server'),
        (r'rabbit\s*mq|rabbitmq', 'RabbitMQ', 'component'),
    ]
    for rx, label, ntype in checks:
        if re.search(rx, t, re.I):
            ensure(label, ntype)

    # Prose: WAG connects to AAA and HSS; to IPBB; controllers to IPBB and WAG
    pair_rules = [
        (r'wag.{0,80}(aaa|hss)|(aaa|hss).{0,80}wag', [('MCI WAG', 'MCI AAA Server'), ('MCI WAG', 'MCI HSS')]),
        (r'wag.{0,40}ipbb|ipbb.{0,40}wag', [('MCI WAG', 'MCI IPBB')]),
        (r'wlc.{0,60}ipbb|ipbb.{0,60}wlc', [('MCI IPBB', 'WLC')]),
        (r'prime.{0,60}(ipbb|wifi)|cisco\s*prime', [('CISCO Prime', 'MCI IPBB')]),
        (r'p[\-\s]?gw.{0,40}internet|internet.{0,40}p[\-\s]?gw', [('MCI P-GW', 'Internet')]),
    ]
    for rx, pairs in pair_rules:
        if re.search(rx, tl, re.I | re.S):
            for a, b in pairs:
                edges.append({
                    'from': _node_id(a), 'to': _node_id(b),
                    'label': '', 'evidence': 'narrative',
                })
                ensure(a, _infer_type_from_label(a))
                ensure(b, _infer_type_from_label(b))
    return nodes, edges


def _attach_ips_to_nodes(nodes: list[dict], boxes: list[dict]) -> None:
    """Assign nearest OCR IP annotations to spatial nodes (mutates nodes)."""
    if not nodes or not boxes:
        return
    ip_points = []
    for b in boxes:
        raw = (b.get('text') or '').strip()
        # Allow "172.x.x.x port :1521" → take first IP
        m = _IP_PATTERN.search(raw)
        if not m:
            continue
        ip_points.append({
            'ip': m.group(0),
            'x': float(b.get('x_norm') or 0),
            'y': float(b.get('y_norm') or 0),
        })
    if not ip_points:
        return
    import math
    # IP-centric: each IP goes to its nearest spatial node (avoids cross-column steal)
    positioned = [n for n in nodes if n.get('x_norm') is not None and n.get('y_norm') is not None]
    if not positioned:
        return
    for ipp in ip_points:
        best = None
        best_d = 9.0
        for n in positioned:
            if n.get('ip'):
                continue
            dx = abs(ipp['x'] - float(n['x_norm']))
            dy = abs(ipp['y'] - float(n['y_norm']))
            if dx > 0.18 or dy > 0.28:
                continue
            d = math.hypot(dx * 1.35, dy)  # prefer same column
            if d < best_d:
                best_d = d
                best = n
        if best is not None and best_d <= 0.24 and not best.get('ip'):
            best['ip'] = ipp['ip']


def _inventory_nodes_from_text(text: str, source_doc_type: str = '') -> list[dict]:
    """
    Parse HLD inventory tables: IP + VM Host Name + Site + Prd/DR + Role.
    Produces VM/app/db nodes when diagram OCR alone is thin.
    """
    nodes = []
    seen = set()
    # Flatten OCR wraps so IP / hostname / env / role can sit on separate lines
    flat = re.sub(r'\s+', ' ', text or '')
    row_re = re.compile(
        r'(?P<ip>(?:(?:25[0-5]|2[0-4]\d|[01]?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d?\d))\s+'
        r'(?P<host>[A-Za-z][A-Za-z0-9_\-]{2,48})\s+'
        r'(?:(?P<site>[A-Za-z][A-Za-z0-9_\-]{2,24})\s+)?'
        r'(?P<env>Prd|DR|GDR)\s+'
        r'(?P<role>app|db|web|mq)\b',
        re.I,
    )
    skip_hosts = {
        'vm', 'host', 'name', 'site', 'location', 'role', 'prd', 'ip', 'port',
        'diagram', 'oracle', 'rabbitmq', 'servers', 'server', 'nocr', 'nat',
    }
    for m in row_re.finditer(flat):
        host = m.group('host')
        if host.lower() in skip_hosts:
            continue
        if host.lower() in seen:
            continue
        seen.add(host.lower())
        role = (m.group('role') or 'app').lower()
        ntype = 'database' if role == 'db' else 'server'
        hl = host.lower()
        if 'rabbit' in hl or 'mq' in hl:
            ntype = 'component'
        elif 'apex' in hl:
            ntype = 'server'
        elif 'db' in hl or hl.endswith('db01') or 'stdb' in hl:
            ntype = 'database'
        nodes.append({
            'id': _node_id(host),
            'label': host,
            'type': ntype,
            'ip': m.group('ip'),
            'env': m.group('env'),
            'role': role,
            'site': m.group('site') or '',
            'sources': [source_doc_type] if source_doc_type else [],
            'x_norm': None,
            'y_norm': None,
            'evidence': 'inventory_table',
        })
    return nodes


def parse_network_design(
    full_text: str,
    source_doc_type: str = '',
    diagram_boxes: list[dict] | None = None,
) -> dict:
    """
    Build design graph from:
      1) spatial OCR boxes on topology figures (primary)
      2) HLD/LLD narrative (FA/EN)
      3) inventory tables (IP / VM / role)
    Nodes may include x_norm/y_norm for diagram-faithful SVG layout.
    """
    text = full_text or ''
    zones = set()
    layers = set()
    ips = []
    for m in _IP_PATTERN.finditer(text):
        ip = m.group(0)
        if ip not in ips:
            ips.append(ip)
    if re.search(r'\binternet\b|اینترنت|اينترنت', text, re.I):
        zones.add('Internet')

    spatial_nodes = _merge_ocr_label_boxes(diagram_boxes or [])
    for n in spatial_nodes:
        n['sources'] = [source_doc_type] if source_doc_type else []
    spatial_nodes = _dedupe_spatial_nodes(spatial_nodes)
    _attach_ips_to_nodes(spatial_nodes, diagram_boxes or [])
    spatial_edges = _spatial_edges(spatial_nodes)

    narr_nodes, narr_edges = _narrative_nodes_and_edges(text, source_doc_type)
    inv_nodes = _inventory_nodes_from_text(text, source_doc_type)
    spatial_labels = {(n.get('label') or '') for n in spatial_nodes}

    # Merge — spatial instances win; skip narrative clones of multi-instance / already-seen labels
    by_id: dict[str, dict] = {}
    for n in spatial_nodes:
        nid = n.get('id') or _node_id(n.get('label') or '')
        if not nid:
            continue
        entry = {
            'id': nid,
            'label': n.get('label') or nid,
            'type': n.get('type') or _infer_type_from_label(n.get('label') or ''),
            'x_norm': n.get('x_norm'),
            'y_norm': n.get('y_norm'),
            'sources': list(n.get('sources') or ([source_doc_type] if source_doc_type else [])),
            'evidence': 'diagram_ocr' if n.get('x_norm') is not None else 'narrative',
        }
        if n.get('ip'):
            entry['ip'] = n.get('ip')
        by_id[nid] = entry
    for n in narr_nodes:
        label = n.get('label') or ''
        if label in _MULTI_INSTANCE_LABELS and any(
            (s.get('label') or '') == label for s in spatial_nodes
        ):
            continue  # diagram already has the real instances
        if label in spatial_labels and label not in _MULTI_INSTANCE_LABELS:
            continue
        nid = n.get('id') or _node_id(label)
        if not nid or nid in by_id:
            continue
        by_id[nid] = {
            'id': nid,
            'label': label or nid,
            'type': n.get('type') or _infer_type_from_label(label),
            'x_norm': n.get('x_norm'),
            'y_norm': n.get('y_norm'),
            'sources': list(n.get('sources') or ([source_doc_type] if source_doc_type else [])),
            'evidence': 'narrative',
        }

    # Inventory VMs: always useful; skip if same hostname already present
    for n in inv_nodes:
        label = n.get('label') or ''
        nid = n.get('id') or _node_id(label)
        if not nid or nid in by_id:
            continue
        # Avoid near-duplicates of diagram logical nodes (e.g. keep NOCR box, skip mcinocr host collapse)
        by_id[nid] = {
            'id': nid,
            'label': label,
            'type': n.get('type') or _infer_type_from_label(label),
            'x_norm': None,
            'y_norm': None,
            'ip': n.get('ip'),
            'env': n.get('env'),
            'role': n.get('role'),
            'sources': list(n.get('sources') or ([source_doc_type] if source_doc_type else [])),
            'evidence': 'inventory_table',
        }

    # Remap narrative edges that used generic aggregation-switch / ap ids onto spatial instances
    label_to_ids: dict[str, list[str]] = {}
    for nid, n in by_id.items():
        label_to_ids.setdefault(n.get('label') or '', []).append(nid)

    edge_keys = set()
    edges = []
    for e in spatial_edges + narr_edges:
        a, b = e.get('from'), e.get('to')
        if not a or not b:
            continue
        if a not in by_id or b not in by_id:
            continue
        key = tuple(sorted((a, b)))
        if key in edge_keys:
            continue
        edge_keys.add(key)
        edges.append(e)

    node_list = list(by_id.values())
    # Prefer spatial order when available
    node_list.sort(key=lambda n: (
        n['y_norm'] if n.get('y_norm') is not None else 9,
        n['x_norm'] if n.get('x_norm') is not None else 9,
        n['label'].lower(),
    ))

    return {
        'nodes': node_list,
        'edges': edges,
        'zones': sorted(zones),
        'layers': sorted(layers),
        'ips': ips[:40],
        'layout': 'spatial' if any(n.get('x_norm') is not None for n in node_list) else 'layered',
        'stats': {
            'node_count': len(node_list),
            'edge_count': len(edges),
            'zone_count': len(zones),
            'ip_count': len(ips),
            'spatial_nodes': sum(1 for n in node_list if n.get('x_norm') is not None),
        },
    }


def _save_preview_images(service_code: str, doc_type: str, preview_pngs: list[tuple[int, bytes]]) -> list[dict]:
    """Write preview PNGs under media/design_ocr/<code>/ and return public URLs."""
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    saved = []
    base = f'design_ocr/{service_code}'
    safe_type = re.sub(r'[^A-Za-z0-9_-]+', '_', doc_type)
    for page_no, png in preview_pngs:
        rel = f'{base}/{safe_type}_p{page_no}.png'
        try:
            if default_storage.exists(rel):
                default_storage.delete(rel)
            path = default_storage.save(rel, ContentFile(png))
            saved.append({
                'page': page_no,
                'doc_type': doc_type,
                'url': default_storage.url(path),
            })
        except Exception as exc:
            logger.warning('Could not save design preview %s: %s', rel, exc)
    return saved


def _save_graph_preview(
    service_code: str, doc_type: str, page: int, image_index: int, png: bytes | None
) -> str | None:
    if not png:
        return None
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage

    safe_type = re.sub(r'[^A-Za-z0-9_-]+', '_', doc_type)
    rel = f'design_ocr/{service_code}/{safe_type}_p{page}_img{image_index}.png'
    try:
        if default_storage.exists(rel):
            default_storage.delete(rel)
        path = default_storage.save(rel, ContentFile(png))
        return default_storage.url(path)
    except Exception as exc:
        logger.warning('Could not save graph preview %s: %s', rel, exc)
        return None


def build_designs_from_extract(
    extracted: dict,
    source_doc_type: str = '',
) -> dict:
    """
    Build one Design graph per diagram figure/page found in the extract.
    Falls back to a single merged graph when no diagram groups exist.
    """
    full_text = extracted.get('full_text') or ''
    groups = list(extracted.get('diagram_groups') or [])
    graphs = []

    # Prefer per-figure groups; if empty, synthesize one group from all boxes
    if not groups and (extracted.get('diagram_boxes') or full_text):
        groups = [{
            'page': 1,
            'image_index': 0,
            'score': 0,
            'boxes': extracted.get('diagram_boxes') or [],
            'text': full_text,
            'preview_png': None,
            'source': 'merged',
        }]

    # Sort by page then image index for stable Design numbering
    groups.sort(key=lambda g: (int(g.get('page') or 0), int(g.get('image_index') or 0)))

    for gi, g in enumerate(groups):
        page = int(g.get('page') or 1)
        img_i = int(g.get('image_index') or 0)
        # Scope narrative/inventory text to this page when possible
        page_text = ''
        for p in extracted.get('pages') or []:
            if int(p.get('page') or 0) == page:
                page_text = p.get('text') or ''
                break
        scope_text = (g.get('text') or '') + '\n' + page_text
        # First graph also gets doc-level inventory so VMs aren't lost
        parse_text = scope_text if gi > 0 else (full_text or scope_text)

        parsed = parse_network_design(
            parse_text,
            source_doc_type=source_doc_type,
            diagram_boxes=g.get('boxes') or [],
        )
        # Skip empty / near-empty figures
        node_n = len(parsed.get('nodes') or [])
        spatial_n = sum(1 for n in (parsed.get('nodes') or []) if n.get('x_norm') is not None)
        if node_n < 1:
            continue
        if spatial_n < 2 and node_n < 3 and (g.get('score') or 0) < 8:
            continue

        title_bits = [source_doc_type or 'Doc', f'page {page}']
        if img_i > 0:
            title_bits.append(f'figure {img_i}')
        graph_id = f'{_node_id(source_doc_type or "doc")}-p{page}-f{img_i or gi + 1}'
        graphs.append({
            'id': graph_id,
            'title': ' · '.join(title_bits),
            'doc_type': source_doc_type,
            'page': page,
            'image_index': img_i,
            'nodes': parsed.get('nodes') or [],
            'edges': parsed.get('edges') or [],
            'zones': parsed.get('zones') or [],
            'layers': parsed.get('layers') or [],
            'ips': parsed.get('ips') or [],
            'layout': parsed.get('layout') or 'layered',
            'stats': parsed.get('stats') or {},
            'preview_png': g.get('preview_png'),
            'preview_url': None,
        })

    # If still nothing useful, one fallback parse on full doc
    if not graphs:
        parsed = parse_network_design(
            full_text,
            source_doc_type=source_doc_type,
            diagram_boxes=extracted.get('diagram_boxes') or [],
        )
        if parsed.get('nodes'):
            graphs.append({
                'id': f'{_node_id(source_doc_type or "doc")}-all',
                'title': f'{source_doc_type or "Document"} · full',
                'doc_type': source_doc_type,
                'page': None,
                'image_index': 0,
                'nodes': parsed.get('nodes') or [],
                'edges': parsed.get('edges') or [],
                'zones': parsed.get('zones') or [],
                'layers': parsed.get('layers') or [],
                'ips': parsed.get('ips') or [],
                'layout': parsed.get('layout') or 'layered',
                'stats': parsed.get('stats') or {},
                'preview_png': None,
                'preview_url': None,
            })

    # Aggregate view = first graph for backward compatibility (+ union stats)
    first = graphs[0] if graphs else {
        'nodes': [], 'edges': [], 'zones': [], 'layers': [], 'ips': [], 'layout': 'layered', 'stats': {},
    }
    all_nodes = []
    all_edges = []
    seen_n = set()
    seen_e = set()
    for g in graphs:
        for n in g.get('nodes') or []:
            nid = n.get('id')
            if nid and nid not in seen_n:
                seen_n.add(nid)
                all_nodes.append(n)
        for e in g.get('edges') or []:
            key = tuple(sorted((e.get('from'), e.get('to'))))
            if key[0] and key[1] and key not in seen_e:
                seen_e.add(key)
                all_edges.append(e)

    return {
        'graphs': graphs,
        'nodes': first.get('nodes') or [],
        'edges': first.get('edges') or [],
        'zones': first.get('zones') or [],
        'layers': first.get('layers') or [],
        'ips': first.get('ips') or [],
        'layout': first.get('layout') or 'layered',
        'stats': {
            'node_count': len(first.get('nodes') or []),
            'edge_count': len(first.get('edges') or []),
            'zone_count': len(first.get('zones') or []),
            'ip_count': len(first.get('ips') or []),
            'spatial_nodes': sum(1 for n in (first.get('nodes') or []) if n.get('x_norm') is not None),
            'graph_count': len(graphs),
            'total_node_count': len(all_nodes),
            'total_edge_count': len(all_edges),
        },
    }


def extract_design_for_service(service_code: str, force: bool = False) -> dict:
    """
    Run hybrid OCR+parse for all design docs of a service.
    Upserts ServiceDesignArtifact rows. Returns aggregated payload for UI.
    """
    from .models import ServiceCatalog, ServiceDesignArtifact

    code = (service_code or '').strip()
    if not code:
        return {'success': False, 'message': 'service_code required', 'design': None}

    lock = _get_extract_lock(code)
    if not lock.acquire(blocking=False):
        return {'success': False, 'message': 'extraction already running', 'design': _load_design_payload(code)}

    try:
        catalog = ServiceCatalog.objects.filter(service_code_id=code, is_deleted=False).first()
        docs = list_design_documents(catalog.service_documents if catalog else {})
        if not docs:
            # Mark empty
            ServiceDesignArtifact.objects.update_or_create(
                service_code=code,
                source_doc_type='_aggregate',
                defaults={
                    'status': ServiceDesignArtifact.STATUS_EMPTY,
                    'source_file_url': '',
                    'source_file_hash': '',
                    'ocr_engines': [],
                    'raw_text': '',
                    'design_json': {'nodes': [], 'edges': [], 'zones': [], 'layers': [], 'ips': [], 'stats': {}, 'documents': []},
                    'preview_images': [],
                    'page_details': [],
                    'error_message': '',
                    'extracted_at': timezone.now(),
                },
            )
            return {'success': True, 'message': 'no design documents', 'design': _load_design_payload(code)}

        aggregated_text_parts = []
        all_nodes: dict[str, dict] = {}
        all_edges = []
        edge_keys = set()
        all_zones = set()
        all_layers = set()
        all_ips = []
        all_previews = []
        all_graphs: list[dict] = []
        doc_summaries = []
        engines = set()
        page_details = []

        for doc in docs:
            dtype = doc['doc_type']
            path = doc.get('path')
            url = doc.get('url') or ''
            if not doc.get('exists') or not path:
                ServiceDesignArtifact.objects.update_or_create(
                    service_code=code,
                    source_doc_type=dtype,
                    defaults={
                        'status': ServiceDesignArtifact.STATUS_FAILED,
                        'source_file_url': url,
                        'source_file_hash': '',
                        'error_message': 'file not found on disk',
                        'extracted_at': timezone.now(),
                    },
                )
                doc_summaries.append({'doc_type': dtype, 'status': 'failed', 'message': 'file missing'})
                continue

            if not path or not os.path.isfile(path):
                ServiceDesignArtifact.objects.update_or_create(
                    service_code=code,
                    source_doc_type=dtype,
                    defaults={
                        'status': ServiceDesignArtifact.STATUS_FAILED,
                        'source_file_url': url,
                        'source_file_hash': '',
                        'error_message': 'file not found on disk',
                        'extracted_at': timezone.now(),
                    },
                )
                doc_summaries.append({'doc_type': dtype, 'status': 'failed', 'message': 'file missing'})
                continue

            file_hash = _file_sha256(path)
            if not file_hash:
                ServiceDesignArtifact.objects.update_or_create(
                    service_code=code,
                    source_doc_type=dtype,
                    defaults={
                        'status': ServiceDesignArtifact.STATUS_FAILED,
                        'source_file_url': url,
                        'source_file_hash': '',
                        'error_message': 'file disappeared during OCR (deleted/replaced)',
                        'extracted_at': timezone.now(),
                    },
                )
                doc_summaries.append({'doc_type': dtype, 'status': 'failed', 'message': 'file disappeared'})
                continue

            existing = ServiceDesignArtifact.objects.filter(
                service_code=code, source_doc_type=dtype
            ).first()
            if (
                not force
                and existing
                and existing.status == ServiceDesignArtifact.STATUS_READY
                and existing.source_file_hash == file_hash
                and existing.design_json
            ):
                # Reuse cached
                design = existing.design_json or {}
                doc_summaries.append({
                    'doc_type': dtype, 'status': 'cached',
                    'stats': design.get('stats') or {},
                    'engines': existing.ocr_engines or [],
                })
                aggregated_text_parts.append(f'===== {dtype} =====\n{existing.raw_text or ""}')
                cached_graphs = design.get('graphs') or []
                if cached_graphs:
                    all_graphs.extend(cached_graphs)
                else:
                    # Legacy single-graph cache → wrap as one Design
                    all_graphs.append({
                        'id': f'{_node_id(dtype)}-legacy',
                        'title': f'{dtype} · design',
                        'doc_type': dtype,
                        'page': None,
                        'nodes': design.get('nodes') or [],
                        'edges': design.get('edges') or [],
                        'zones': design.get('zones') or [],
                        'layers': design.get('layers') or [],
                        'ips': design.get('ips') or [],
                        'layout': design.get('layout') or 'layered',
                        'stats': design.get('stats') or {},
                        'preview_url': None,
                    })
                for n in design.get('nodes') or []:
                    nid = n.get('id')
                    if nid and nid not in all_nodes:
                        all_nodes[nid] = n
                for g in cached_graphs:
                    for n in g.get('nodes') or []:
                        nid = n.get('id')
                        if nid and nid not in all_nodes:
                            all_nodes[nid] = n
                    for e in g.get('edges') or []:
                        key = tuple(sorted((e.get('from'), e.get('to'))))
                        if key[0] and key[1] and key not in edge_keys:
                            edge_keys.add(key)
                            all_edges.append(e)
                for e in design.get('edges') or []:
                    key = tuple(sorted((e.get('from'), e.get('to'))))
                    if key[0] and key[1] and key not in edge_keys:
                        edge_keys.add(key)
                        all_edges.append(e)
                all_zones.update(design.get('zones') or [])
                all_layers.update(design.get('layers') or [])
                for ip in design.get('ips') or []:
                    if ip not in all_ips:
                        all_ips.append(ip)
                all_previews.extend(existing.preview_images or [])
                engines.update(existing.ocr_engines or [])
                page_details.append({'doc_type': dtype, 'pages': existing.page_details or []})
                continue

            # Do not re-spam OCR when the same file already failed for missing deps
            if (
                not force
                and existing
                and existing.status == ServiceDesignArtifact.STATUS_FAILED
                and existing.source_file_hash == file_hash
                and _is_missing_dep_error(existing.error_message)
            ):
                doc_summaries.append({
                    'doc_type': dtype,
                    'status': 'failed',
                    'message': existing.error_message or 'OCR dependency missing',
                })
                continue

            ext = (doc.get('ext') or '').lower()
            deps_ok, deps_msg = design_ocr_deps_ready_for(ext)
            if not deps_ok:
                ServiceDesignArtifact.objects.update_or_create(
                    service_code=code,
                    source_doc_type=dtype,
                    defaults={
                        'status': ServiceDesignArtifact.STATUS_FAILED,
                        'source_file_url': url,
                        'source_file_hash': file_hash,
                        'error_message': deps_msg[:2000],
                        'extracted_at': timezone.now(),
                    },
                )
                doc_summaries.append({'doc_type': dtype, 'status': 'failed', 'message': deps_msg})
                continue

            # Mark running
            ServiceDesignArtifact.objects.update_or_create(
                service_code=code,
                source_doc_type=dtype,
                defaults={
                    'status': ServiceDesignArtifact.STATUS_RUNNING,
                    'source_file_url': url,
                    'source_file_hash': file_hash,
                    'error_message': '',
                },
            )

            try:
                if ext == '.pdf':
                    extracted = extract_pdf_hybrid(path, run_ocr=True)
                elif ext in ('.jpg', '.jpeg', '.png'):
                    from PIL import Image
                    import numpy as np
                    rgb = np.asarray(Image.open(path).convert('RGB'))
                    ocr_page = _ocr_page_image_easyocr(rgb, 1)
                    boxes = list(ocr_page.get('boxes') or [])
                    for b in boxes:
                        b['page'] = 1
                    extracted = {
                        'pages': [ocr_page],
                        'full_text': ocr_page.get('text') or '',
                        'page_count': 1,
                        'ocr_pages_run': 1,
                        'engines': ['easyocr'],
                        'preview_pngs': [],
                        'diagram_boxes': boxes,
                        'diagram_groups': [{
                            'page': 1,
                            'image_index': 1,
                            'score': _score_diagram_ocr(ocr_page),
                            'boxes': boxes,
                            'text': ocr_page.get('text') or '',
                            'preview_png': None,
                            'source': 'easyocr',
                        }],
                        'elapsed_sec': 0,
                    }
                else:
                    raise ValueError(f'unsupported extension {ext}')

                design = build_designs_from_extract(extracted, source_doc_type=dtype)
                # Persist per-graph preview images; strip raw png bytes from JSON
                for gi, g in enumerate(design.get('graphs') or []):
                    url_prev = _save_graph_preview(
                        code, dtype,
                        int(g.get('page') or 1),
                        int(g.get('image_index') or (gi + 1)),
                        g.pop('preview_png', None),
                    )
                    g['preview_url'] = url_prev
                    g['title'] = f"Design {len(all_graphs) + gi + 1} · {g.get('title') or dtype}"
                previews = _save_preview_images(code, dtype, extracted.get('preview_pngs') or [])
                engines.update(extracted.get('engines') or [])

                ServiceDesignArtifact.objects.update_or_create(
                    service_code=code,
                    source_doc_type=dtype,
                    defaults={
                        'status': ServiceDesignArtifact.STATUS_READY,
                        'source_file_url': url,
                        'source_file_hash': file_hash,
                        'ocr_engines': list(extracted.get('engines') or []),
                        'raw_text': (extracted.get('full_text') or '')[:200000],
                        'design_json': design,
                        'preview_images': previews,
                        'page_details': [
                            {
                                'page': p.get('page'),
                                'char_count': p.get('char_count'),
                                'sources': p.get('sources'),
                                'used_ocr': p.get('used_ocr'),
                                'diagram_group_count': p.get('diagram_group_count'),
                            }
                            for p in (extracted.get('pages') or [])
                        ],
                        'error_message': '',
                        'extracted_at': timezone.now(),
                    },
                )
                aggregated_text_parts.append(f'===== {dtype} =====\n{extracted.get("full_text") or ""}')
                all_graphs.extend(design.get('graphs') or [])
                for g in design.get('graphs') or []:
                    for n in g.get('nodes') or []:
                        nid = n.get('id')
                        if nid and nid not in all_nodes:
                            all_nodes[nid] = n
                    for e in g.get('edges') or []:
                        key = tuple(sorted((e.get('from'), e.get('to'))))
                        if key[0] and key[1] and key not in edge_keys:
                            edge_keys.add(key)
                            all_edges.append(e)
                    all_zones.update(g.get('zones') or [])
                    all_layers.update(g.get('layers') or [])
                    for ip in g.get('ips') or []:
                        if ip not in all_ips:
                            all_ips.append(ip)
                all_previews.extend(previews)
                page_details.append({
                    'doc_type': dtype,
                    'pages': [
                        {
                            'page': p.get('page'),
                            'char_count': p.get('char_count'),
                            'sources': p.get('sources'),
                            'used_ocr': p.get('used_ocr'),
                        }
                        for p in (extracted.get('pages') or [])
                    ],
                    'elapsed_sec': extracted.get('elapsed_sec'),
                    'graph_count': len(design.get('graphs') or []),
                })
                doc_summaries.append({
                    'doc_type': dtype,
                    'status': 'ready',
                    'stats': design.get('stats') or {},
                    'engines': extracted.get('engines') or [],
                    'ocr_pages_run': extracted.get('ocr_pages_run') or 0,
                    'graph_count': len(design.get('graphs') or []),
                })
            except Exception as exc:
                err_txt = str(exc)
                if isinstance(exc, ModuleNotFoundError) or _is_missing_dep_error(err_txt):
                    # One-line warning only — deps probe already logged once
                    logger.warning('Design OCR skipped for %s/%s: %s', code, dtype, err_txt)
                    err_txt = (
                        f"Missing Python package: {err_txt}. "
                        "Install offline OCR wheels into C:\\NewProject\\WF then restart Waitress."
                    )
                else:
                    logger.error('Design OCR failed for %s/%s: %s', code, dtype, exc, exc_info=True)
                ServiceDesignArtifact.objects.update_or_create(
                    service_code=code,
                    source_doc_type=dtype,
                    defaults={
                        'status': ServiceDesignArtifact.STATUS_FAILED,
                        'source_file_url': url,
                        'source_file_hash': file_hash,
                        'error_message': err_txt[:1000],
                        'extracted_at': timezone.now(),
                    },
                )
                doc_summaries.append({'doc_type': dtype, 'status': 'failed', 'message': err_txt})

        # Re-number Design titles globally 1..N
        for i, g in enumerate(all_graphs):
            base_title = g.get('title') or ''
            # Strip prior "Design N ·" if re-aggregating
            base_title = re.sub(r'^Design\s+\d+\s*·\s*', '', base_title).strip() or (g.get('doc_type') or 'Design')
            g['title'] = f'Design {i + 1} · {base_title}'
            g['index'] = i + 1

        first_graph = all_graphs[0] if all_graphs else {}
        node_vals = list(all_nodes.values())
        aggregate = {
            'graphs': all_graphs,
            'active_graph_id': first_graph.get('id'),
            'nodes': first_graph.get('nodes') or node_vals,
            'edges': first_graph.get('edges') or all_edges,
            'zones': sorted(all_zones),
            'layers': sorted(all_layers),
            'ips': all_ips[:60],
            'layout': first_graph.get('layout') or (
                'spatial' if any(n.get('x_norm') is not None for n in node_vals) else 'layered'
            ),
            'stats': {
                'node_count': len(first_graph.get('nodes') or []),
                'edge_count': len(first_graph.get('edges') or []),
                'zone_count': len(all_zones),
                'ip_count': len(all_ips),
                'document_count': len(doc_summaries),
                'spatial_nodes': sum(
                    1 for n in (first_graph.get('nodes') or []) if n.get('x_norm') is not None
                ),
                'graph_count': len(all_graphs),
                'total_node_count': len(all_nodes),
                'total_edge_count': len(all_edges),
            },
            'documents': doc_summaries,
        }
        status = ServiceDesignArtifact.STATUS_READY
        if not all_graphs and not all_nodes and not any(d.get('status') == 'ready' for d in doc_summaries):
            if any(d.get('status') == 'failed' for d in doc_summaries):
                status = ServiceDesignArtifact.STATUS_FAILED
            else:
                status = ServiceDesignArtifact.STATUS_EMPTY

        ServiceDesignArtifact.objects.update_or_create(
            service_code=code,
            source_doc_type='_aggregate',
            defaults={
                'status': status,
                'source_file_url': '',
                'source_file_hash': '',
                'ocr_engines': sorted(engines),
                'raw_text': '\n\n'.join(aggregated_text_parts)[:250000],
                'design_json': aggregate,
                'preview_images': all_previews[:20],
                'page_details': page_details,
                'error_message': '',
                'extracted_at': timezone.now(),
            },
        )
        return {'success': True, 'message': 'ok', 'design': _load_design_payload(code)}
    finally:
        lock.release()


def _load_design_payload(service_code: str) -> dict:
    from .models import ServiceDesignArtifact

    code = (service_code or '').strip()
    agg = ServiceDesignArtifact.objects.filter(
        service_code=code, source_doc_type='_aggregate'
    ).first()
    per_docs = list(
        ServiceDesignArtifact.objects.filter(service_code=code)
        .exclude(source_doc_type='_aggregate')
        .order_by('source_doc_type')
    )
    if not agg:
        return {
            'status': 'empty',
            'nodes': [],
            'edges': [],
            'zones': [],
            'layers': [],
            'ips': [],
            'stats': {},
            'documents': [],
            'preview_images': [],
            'raw_text': '',
            'ocr_engines': [],
            'extracted_at': None,
            'page_details': [],
        }
    design = agg.design_json if isinstance(agg.design_json, dict) else {}
    graphs = design.get('graphs') or []
    if not graphs and (design.get('nodes') or []):
        graphs = [{
            'id': 'design-1',
            'title': 'Design 1',
            'index': 1,
            'nodes': design.get('nodes') or [],
            'edges': design.get('edges') or [],
            'layout': design.get('layout'),
            'stats': design.get('stats') or {},
        }]
    active_id = design.get('active_graph_id') or (graphs[0].get('id') if graphs else None)
    active = next((g for g in graphs if g.get('id') == active_id), None) or (graphs[0] if graphs else {})
    nodes = active.get('nodes') or design.get('nodes') or []
    edges = active.get('edges') or design.get('edges') or []
    layout = active.get('layout') or design.get('layout')
    if not layout:
        spatial_n = sum(1 for n in nodes if n.get('x_norm') is not None and n.get('y_norm') is not None)
        layout = 'spatial' if spatial_n >= max(1, int(len(nodes) * 0.3)) else 'layered'
    stats = dict(design.get('stats') or {})
    stats['graph_count'] = len(graphs)
    if active.get('stats'):
        stats['node_count'] = active['stats'].get('node_count', len(nodes))
        stats['edge_count'] = active['stats'].get('edge_count', len(edges))
    return {
        'status': agg.status,
        'graphs': graphs,
        'active_graph_id': active_id,
        'nodes': nodes,
        'edges': edges,
        'zones': design.get('zones') or [],
        'layers': design.get('layers') or [],
        'ips': design.get('ips') or [],
        'layout': layout,
        'stats': stats,
        'documents': design.get('documents') or [
            {
                'doc_type': d.source_doc_type,
                'status': d.status,
                'engines': d.ocr_engines or [],
                'error': d.error_message or '',
            }
            for d in per_docs
        ],
        'preview_images': agg.preview_images or [],
        'raw_text': agg.raw_text or '',
        'ocr_engines': agg.ocr_engines or [],
        'extracted_at': agg.extracted_at.isoformat() if agg.extracted_at else None,
        'page_details': agg.page_details or [],
        'error_message': agg.error_message or '',
    }


def get_or_extract_design(service_code: str, auto_extract_if_missing: bool = True) -> dict:
    """Load cached aggregate design; optionally kick sync extract if missing."""
    payload = _load_design_payload(service_code)
    if payload.get('status') in ('ready', 'empty', 'failed', 'running') and (
        payload.get('nodes') or payload.get('status') != 'empty' or not auto_extract_if_missing
    ):
        # If never extracted (no aggregate row effectively empty with no docs info), try extract
        if payload.get('status') == 'empty' and auto_extract_if_missing:
            from .models import ServiceCatalog
            catalog = ServiceCatalog.objects.filter(
                service_code_id=service_code, is_deleted=False
            ).first()
            docs = list_design_documents(catalog.service_documents if catalog else {})
            if docs:
                return extract_design_for_service(service_code, force=False).get('design') or payload
        return payload
    if auto_extract_if_missing:
        return extract_design_for_service(service_code, force=False).get('design') or payload
    return payload


def spawn_design_extract(service_code: str, force: bool = False) -> None:
    """Background thread extract after catalog upload (non-blocking)."""
    code = (service_code or '').strip()
    if not code:
        return

    def _run():
        try:
            # Allow Django DB connections in thread
            from django.db import connection
            connection.close()
            extract_design_for_service(code, force=force)
        except Exception as exc:
            logger.error('Background design OCR failed for %s: %s', code, exc, exc_info=True)
        finally:
            try:
                from django.db import connection as conn2
                conn2.close()
            except Exception:
                pass

    t = threading.Thread(target=_run, name=f'design-ocr-{code}', daemon=True)
    t.start()
