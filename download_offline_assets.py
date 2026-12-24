"""Download offline fonts/icons before deploy."""
import io, shutil, zipfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "services" / "static" / "services"
MIRROR = ROOT / "static" / "services"

def ensure(path):
    path.mkdir(parents=True, exist_ok=True)

def download(url, dest):
    ensure(dest.parent)
    print(dest.relative_to(ROOT))
    dest.write_bytes(urlopen(url, timeout=120).read())

def mirror(src, dest):
    if not src.exists():
        return
    ensure(dest)
    for item in src.rglob("*"):
        target = dest / item.relative_to(src)
        if item.is_dir():
            ensure(target)
        else:
            ensure(target.parent)
            shutil.copy2(item, target)

webfonts = STATIC / "webfonts"
fa_base = "https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0/webfonts"
for name in ("fa-solid-900.woff2", "fa-regular-400.woff2", "fa-brands-400.woff2"):
    download(f"{fa_base}/{name}", webfonts / name)

fonts = STATIC / "fonts"
with urlopen("https://github.com/rastikerdar/vazirmatn/releases/download/v33.003/vazirmatn-v33.003.zip", timeout=120) as resp:
    with zipfile.ZipFile(io.BytesIO(resp.read())) as zf:
        entry = next(n for n in zf.namelist() if n.endswith("Vazirmatn[wght].woff2"))
        ensure(fonts)
        (fonts / "Vazirmatn[wght].woff2").write_bytes(zf.read(entry))

with urlopen("https://github.com/MohammadRaziei/fonts/releases/download/fa-Bseries/fonts.zip", timeout=120) as resp:
    with zipfile.ZipFile(io.BytesIO(resp.read())) as zf:
        entry = next(n for n in zf.namelist() if n.endswith("B Koodak Bold.ttf"))
        (fonts / "B_Koodak_Bold_0.ttf").write_bytes(zf.read(entry))

user_logs = fonts / "user_logs"
download("https://cdn.jsdelivr.net/npm/@fontsource-variable/manrope@5.2.5/files/manrope-latin-wght-normal.woff2", user_logs / "Manrope[wght].woff2")
download("https://cdn.jsdelivr.net/npm/@fontsource-variable/sora@5.2.5/files/sora-latin-wght-normal.woff2", user_logs / "Sora[wght].woff2")

icons = STATIC / "icons"
# Generic UI icons (Iconify MDI) — only when missing, so Flaticon assets are not overwritten.
mdi_icon_map = {
    "menu-2976215.png": "mdi/menu",
    "ticket_analysis/dashboard.png": "mdi/chart-bar",
    "ticket_analysis/operational-layer.png": "mdi/cog-outline",
    "ticket_analysis/rca-layer.png": "mdi/magnify",
    "ticket_analysis/improvement-layer.png": "mdi/lightbulb-on-outline",
    "ticket_analysis/clear-filter.png": "mdi/filter-off-outline",
    "ticket_analysis/my-activity.png": "mdi/account-clock-outline",
}
for rel, icon in mdi_icon_map.items():
    dest = icons / rel
    if dest.exists():
        print(f"skip (exists) {dest.relative_to(ROOT)}")
        continue
    url = f"https://api.iconify.design/{icon}.png?width=128&height=128&color=%23263367"
    download(url, dest)

# Engagement icons — Flaticon free PNGs (offline copies for ticket-analysis-new)
flaticon_map = {
    "ticket_analysis/activity/phone.png": "https://cdn-icons-png.flaticon.com/512/159/159832.png",
    "ticket_analysis/activity/email.png": "https://cdn-icons-png.flaticon.com/512/646/646094.png",
    "ticket_analysis/activity/meeting.png": "https://cdn-icons-png.flaticon.com/512/3050/3050431.png",
    "ticket_analysis/activity/escalation.png": "https://cdn-icons-png.flaticon.com/512/15597/15597693.png",
}
for rel, url in flaticon_map.items():
    download(url, icons / rel)

for sub in ("webfonts", "fonts", "icons", "css"):
    mirror(STATIC / sub, MIRROR / sub)
print("Done.")
