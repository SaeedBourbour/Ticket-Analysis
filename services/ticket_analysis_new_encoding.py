"""UTF-8 / Persian text helpers for SFTP CSV import and TAN view preview."""
from __future__ import annotations

import io
import unicodedata
from pathlib import Path

# Order matters: BOM-aware UTF-8 first, then common Persian Windows encodings.
TAN_CSV_ENCODINGS = (
    'utf-8-sig',
    'utf-8',
    'cp1256',
    'windows-1256',
    'iso-8859-1',
)

# UTF-8 BOM mis-decoded as Latin-1/Windows-1252 (shows as ï»¿ before first column name).
_MOJIBAKE_BOM_PREFIX = 'ï»¿'


def normalize_csv_column_name(name: object) -> str:
    """Strip BOM and whitespace from CSV header / payload keys."""
    text = '' if name is None else str(name).strip()
    if not text:
        return ''
    if text.startswith('\ufeff'):
        text = text.lstrip('\ufeff').strip()
    if text.startswith(_MOJIBAKE_BOM_PREFIX):
        text = text[len(_MOJIBAKE_BOM_PREFIX) :].strip()
    return text


def payload_get(payload: dict | None, column: str) -> object:
    """Read payload field by name, tolerating BOM-prefixed keys from legacy imports."""
    if not payload or not column:
        return None
    target = normalize_csv_column_name(column)
    if not target:
        return None
    if target in payload:
        return payload[target]
    target_upper = target.upper()
    for key, value in payload.items():
        if normalize_csv_column_name(key).upper() == target_upper:
            return value
    return None


def _arabic_script_count(text: str, sample: int = 80_000) -> int:
    chunk = text[:sample]
    return sum(1 for ch in chunk if '\u0600' <= ch <= '\u06FF' or '\u0750' <= ch <= '\u077F')


def likely_mojibake(text: str) -> bool:
    """True when UTF-8 bytes were likely decoded as Latin-1 (e.g. Ø§Ø±Ø§ÛŒÙ‡)."""
    if not text or len(text) < 2:
        return False
    if any(marker in text for marker in ('Ø', 'Ù', 'Û', 'Ã', 'â€', 'Ù†', 'Ø§')):
        return True
    high = sum(1 for ch in text if 0xC0 <= ord(ch) <= 0xFF)
    return high / max(len(text), 1) > 0.12 and _arabic_script_count(text) == 0


def fix_mojibake(text: str) -> str:
    if not text or not likely_mojibake(text):
        return text
    try:
        raw = text.encode('latin-1')
    except UnicodeEncodeError:
        return text
    try:
        utf8_candidate = raw.decode('utf-8')
        if '\ufffd' not in utf8_candidate and not likely_mojibake(utf8_candidate):
            return unicodedata.normalize('NFC', utf8_candidate)
    except UnicodeDecodeError:
        pass
    for encoding in ('cp1256', 'windows-1256'):
        try:
            candidate = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if '\ufffd' in candidate or likely_mojibake(candidate):
            continue
        return unicodedata.normalize('NFC', candidate)
    return text


def normalize_display_text(value: object) -> str:
    text = '' if value is None else str(value).strip()
    if not text:
        return ''
    text = fix_mojibake(text)
    return unicodedata.normalize('NFC', text)


def _csv_decode_score(text: str) -> int:
    sample = text[:100_000]
    arabic = _arabic_script_count(sample)
    replacements = sample.count('\ufffd')
    mojibake_penalty = 50 if likely_mojibake(sample[:5000]) else 0
    return arabic * 8 - replacements * 120 - mojibake_penalty


def decode_csv_bytes(raw: bytes) -> tuple[str, str]:
    if not raw:
        return '', 'utf-8'
    if raw.startswith(b'\xff\xfe'):
        return raw.decode('utf-16-le'), 'utf-16-le'
    if raw.startswith(b'\xfe\xff'):
        return raw.decode('utf-16-be'), 'utf-16-be'

    best_text = ''
    best_enc = 'utf-8'
    best_score = -10**9
    for encoding in TAN_CSV_ENCODINGS:
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        score = _csv_decode_score(text)
        if score > best_score:
            best_score = score
            best_text = text
            best_enc = encoding

    if best_score <= -10**8:
        return raw.decode('utf-8', errors='replace'), 'utf-8-replace'

    # Prefer cp1256 when UTF-8 decode looks like mojibake but Arabic Windows encoding fits.
    if likely_mojibake(best_text[:8000]):
        try:
            cp_text = raw.decode('cp1256')
        except UnicodeDecodeError:
            cp_text = ''
        if cp_text and _arabic_script_count(cp_text[:80_000]) > _arabic_script_count(best_text[:80_000]):
            return cp_text, 'cp1256'

    return best_text, best_enc


class SftpCsvEncodingError(ValueError):
    """Raised when a remote CSV is not valid UTF-8 (SFTP exports must be UTF-8)."""


def decode_csv_bytes_strict_utf8(raw: bytes, *, label: str = 'CSV') -> tuple[str, str]:
    """
    SFTP CSV policy: UTF-8 only (BOM allowed via utf-8-sig). UTF-16 with BOM is accepted.
    """
    if not raw:
        return '', 'utf-8'
    if raw.startswith(b'\xff\xfe'):
        return raw.decode('utf-16-le'), 'utf-16-le'
    if raw.startswith(b'\xfe\xff'):
        return raw.decode('utf-16-be'), 'utf-16-be'
    try:
        return raw.decode('utf-8-sig'), 'utf-8'
    except UnicodeDecodeError as exc:
        raise SftpCsvEncodingError(
            f'{label}: file must be UTF-8 (with or without BOM). '
            'Re-export SDM/SFTP CSV as UTF-8 so Persian text is stored correctly.',
        ) from exc


def csv_text_io_from_path(path: Path, *, require_utf8: bool = False) -> io.StringIO:
    raw = path.read_bytes()
    if require_utf8:
        text, _enc = decode_csv_bytes_strict_utf8(raw, label=path.name)
    else:
        text, _enc = decode_csv_bytes(raw)
    return io.StringIO(text)


def csv_text_io_from_binary_stream(binary, *, require_utf8: bool = False) -> io.StringIO:
    raw = binary.read()
    if require_utf8:
        text, _enc = decode_csv_bytes_strict_utf8(raw, label='remote CSV')
    else:
        text, _enc = decode_csv_bytes(raw)
    return io.StringIO(text)
