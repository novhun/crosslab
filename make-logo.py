"""Makes every logo size from server/app/images/closslab.png. Run again after changing that file:
    server/.venv/bin/python make-logo.py   then   cd web && npm run build"""
import base64
import io
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent
src = Image.open(ROOT / "server/app/images/closslab.png").convert("RGBA")
# Nearly transparent specks around the edge would show as dirt and make the logo smaller than its box.
alpha = src.getchannel("A")
solid = alpha.point(lambda a: 255 if a > 110 else 0).filter(ImageFilter.MedianFilter(9))
near = solid.filter(ImageFilter.MaxFilter(5))
src.putalpha(Image.composite(alpha, Image.new("L", src.size, 0), near))
src = src.crop(solid.getbbox())


def square(size, margin=0.0, background=None):
    inner = round(size * (1 - 2 * margin))
    img = src.copy()
    img.thumbnail((inner, inner), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), background or (0, 0, 0, 0))
    out.alpha_composite(img, ((size - img.width) // 2, (size - img.height) // 2))
    return out


def save(img, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)
    print(f"{path.relative_to(ROOT)}  {path.stat().st_size // 1024} KB")


WHITE = (255, 255, 255, 255)
save(square(96), ROOT / "web/src/images/logo.png")
save(square(360), ROOT / "web/src/images/logo-large.png")
save(square(64), ROOT / "web/src/images/favicon.png")
save(square(96), ROOT / "server/app/mobile/logo.png")
# Home screen icons are cut to a circle or rounded square, so they need a background and some room.
save(square(192, 0.1, WHITE), ROOT / "server/app/mobile/icon-192.png")
save(square(512, 0.1, WHITE), ROOT / "server/app/mobile/icon-512.png")
save(square(300), ROOT / "server/app/images/logo-report.png")
buf = io.BytesIO()
square(64).save(buf, "PNG", optimize=True)
text = base64.b64encode(buf.getvalue()).decode()
lines = "\n".join(f'    "{text[i:i + 120]}"' for i in range(0, len(text), 120))
(ROOT / "agent/crosslab_agent/logo.py").write_text(f'"""The tray icon, 64 x 64 PNG. Made by make-logo.py; agent updates carry Python files only."""\nPNG = (\n{lines}\n)\n')
