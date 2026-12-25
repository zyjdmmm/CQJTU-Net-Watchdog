# -*- coding: utf-8 -*-
"""Generate the teal tray icon for CampusNetHttp (script watchdog)."""
import os
from PIL import Image, ImageDraw

BASE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(BASE, "assets")
os.makedirs(ASSETS, exist_ok=True)


def render(size=512):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = int(size * 0.04)
    box = [pad, pad, size - pad, size - pad]
    r = int(size * 0.22)
    # teal rounded square background with subtle two-tone band
    d.rounded_rectangle(box, radius=r, fill=(0, 132, 138, 255))
    d.rounded_rectangle(
        [pad, int(size * 0.46), size - pad, size - pad],
        radius=r,
        fill=(0, 105, 112, 255),
    )
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=r, fill=255)
    img.putalpha(mask)

    d = ImageDraw.Draw(img)
    # white lightning bolt (fast direct script / HTTP)
    bolt = [
        (0.56, 0.16),
        (0.30, 0.53),
        (0.47, 0.53),
        (0.42, 0.84),
        (0.70, 0.45),
        (0.52, 0.45),
    ]
    pts = [(int(x * size), int(y * size)) for x, y in bolt]
    d.polygon(pts, fill=(255, 255, 255, 255))

    # green status dot with white rim at bottom-right
    dot_r = int(size * 0.105)
    dx = int(size * 0.76)
    dy = int(size * 0.76)
    rim = int(size * 0.025)
    d.ellipse(
        [dx - dot_r - rim, dy - dot_r - rim, dx + dot_r + rim, dy + dot_r + rim],
        fill=(255, 255, 255, 255),
    )
    d.ellipse(
        [dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r],
        fill=(46, 204, 113, 255),
    )
    return img


def main():
    big = render(512)
    png_path = os.path.join(ASSETS, "app_icon.png")
    ico_path = os.path.join(ASSETS, "app_icon.ico")
    big.save(png_path)
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    big.save(ico_path, format="ICO", sizes=sizes)
    print("icon saved:", ico_path)
    print("icon preview:", png_path)


if __name__ == "__main__":
    main()