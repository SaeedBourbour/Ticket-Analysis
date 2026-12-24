"""One-time patch for magicdata_sync.py - run then delete."""
from pathlib import Path

TARGET = Path(__file__).with_name('magicdata_sync.py')
NEW = Path(__file__).with_name('magicdata_sync_new.py')

if not NEW.exists():
    raise SystemExit('magicdata_sync_new.py missing')

NEW.read_text(encoding='utf-8')  # validate
TARGET.write_text(NEW.read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
print('patched', TARGET)
