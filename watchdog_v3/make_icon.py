# -*- coding: utf-8 -*-
"""Generate the tray/application icon for CampusNetWatchdog."""
import math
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
    # deep blue rounded square background with subtle two-tone bands
    d.rounded_rectangle(box, radius=r, fill=(20, 92, 190, 255))
    d.rounded_rectangle(
        [pad, int(size * 0.46), size - pad, size - pad],
        radius=r,
        fill=(14, 72, 158, 255),
    )
    # clip lower band corners back to outer rounded rect shape
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=r, fill=255)
    img.putalpha(mask)

    d = ImageDraw.Draw(img)
    cx = cy = size // 2
    radius = int(size * 0.27)
    width = max(4, int(size * 0.075))
    # two white circular arrows (refresh/sync)
    d.arc(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        start=200,
        end=340,
        fill=(255, 255, 255, 255),
        width=width,
    )
    d.arc(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        start=20,
        end=160,
        fill=(255, 255, 255, 255),
        width=width,
    )

    def arrow_head(angle_deg, tangent_sign=1):
        a = math.radians(angle_deg)
        # point on circle
        px = cx + radius * math.cos(a)
        py = cy + radius * math.sin(a)
        # tangent direction (clockwise for increasing angle)
        tx = -math.sin(a) * tangent_sign
        ty = math.cos(a) * tangent_sign
        # radial outward direction
        nx = math.cos(a)
        ny = math.sin(a)
        L = size * 0.13
        W = size * 0.085
        tip = (px + tx * L, py + ty * L)
        left = (px - nx * W, py - ny * W)
        right = (px + nx * W, py + ny * W)
        d.polygon([tip, left, right], fill=(255, 255, 255, 255))

    arrow_head(335, tangent_sign=1)
    arrow_head(155, tangent_sign=1)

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