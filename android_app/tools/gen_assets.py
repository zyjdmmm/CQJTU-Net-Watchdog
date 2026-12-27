# -*- coding: utf-8 -*-
"""Generate Android launcher icons and notification status icons (ASCII output only)."""
import math
import os
import sys
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ROOT)
if REPO not in sys.path:
    sys.path.insert(0, REPO)
RES = os.path.join(ROOT, "res")

import icon_render  # noqa: E402


def save_launcher():
    master = icon_render.make_icon(1024, "transparent", 0.015)
    fg = icon_render.make_foreground(432, 0.56)
    fg.save(os.path.join(RES, "drawable-xxxhdpi", "ic_launcher_fg.png"))
    sizes = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for name, px in sizes.items():
        folder = os.path.join(RES, "mipmap-" + name)
        os.makedirs(folder, exist_ok=True)
        master.resize((px, px), Image.LANCZOS).save(os.path.join(folder, "ic_launcher.png"))
    www_dir = os.path.join(ROOT, "assets", "www")
    os.makedirs(www_dir, exist_ok=True)
    master.resize((192, 192), Image.LANCZOS).save(os.path.join(www_dir, "app_icon.png"))
    return master, fg


def draw_white_glyph(name, size=72):
    ss = 4
    big = size * ss
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    cx = cy = big / 2.0
    if name == "online":
        # Shield + check
        pts = [(cx, big * 0.14), (big * 0.76, big * 0.25), (big * 0.76, big * 0.48),
               (big * 0.62, big * 0.70), (cx, big * 0.86), (big * 0.38, big * 0.70),
               (big * 0.24, big * 0.48), (big * 0.24, big * 0.25)]
        d.polygon(pts, fill=white)
        # Cut a check mark by drawing transparent lines
        cut = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cut)
        cd.line([(big * 0.36, big * 0.51), (big * 0.47, big * 0.62), (big * 0.66, big * 0.40)],
                fill=(0, 0, 0, 255), width=int(big * 0.075), joint="curve")
        alpha = cut.split()[3]
        img.putalpha(Image.composite(Image.new("L", (big, big), 0), img.split()[3], alpha))
    elif name == "recovering":
        # Refresh arrows + small dot
        radius = big * 0.32
        bbox = (cx - radius, cy - radius, cx + radius, cy + radius)
        width = int(big * 0.095)
        d.arc(bbox, start=205, end=322, fill=white, width=width)
        d.arc(bbox, start=25, end=142, fill=white, width=width)

        def head(ang):
            rad = math.radians(ang)
            px, py = cx + radius * math.cos(rad), cy + radius * math.sin(rad)
            tx, ty = -math.sin(rad), math.cos(rad)
            nx, ny = math.cos(rad), math.sin(rad)
            L, W = big * 0.14, big * 0.10
            d.polygon([(px + tx * L, py + ty * L),
                       (px - tx * L * 0.2 + nx * W, py - ty * L * 0.2 + ny * W),
                       (px - tx * L * 0.2 - nx * W, py - ty * L * 0.2 - ny * W)], fill=white)

        head(322)
        head(142)
        rr = width / 2.0
        for ang in (205, 25):
            rad = math.radians(ang)
            x, y = cx + radius * math.cos(rad), cy + radius * math.sin(rad)
            d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=white)
    elif name == "offline":
        # Wi-Fi arcs + slash
        thick = int(big * 0.085)
        for r_frac in (0.24, 0.42, 0.60):
            r = big * r_frac
            d.arc((cx - r, cy - r, cx + r, cy + r), start=225, end=315, fill=white, width=thick)
        dot_r = big * 0.065
        d.ellipse((cx - dot_r, cy + big * 0.16 - dot_r, cx + dot_r, cy + big * 0.16 + dot_r), fill=white)
        d.line([(big * 0.17, big * 0.17), (big * 0.83, big * 0.83)], fill=white, width=int(big * 0.10))
    elif name == "starting":
        # Hourglass
        d.polygon([(big * 0.28, big * 0.16), (big * 0.72, big * 0.16), (big * 0.54, big * 0.5),
                   (big * 0.72, big * 0.84), (big * 0.28, big * 0.84), (big * 0.46, big * 0.5)], fill=white)
        d.rectangle((big * 0.22, big * 0.10, big * 0.78, big * 0.19), fill=white)
        d.rectangle((big * 0.22, big * 0.81, big * 0.78, big * 0.90), fill=white)
    return img.resize((size, size), Image.LANCZOS)


def save_notification_icons():
    out_dir = os.path.join(RES, "drawable-xxhdpi")
    icons = {}
    for name in ("online", "recovering", "offline", "starting"):
        ic = draw_white_glyph(name, 72)
        icons[name] = ic
        ic.save(os.path.join(out_dir, "ic_stat_" + name + ".png"))
    return icons


def main():
    master, fg = save_launcher()
    icons = save_notification_icons()
    preview_dir = os.environ.get("TEMP", ROOT)
    preview = Image.new("RGBA", (900, 360), (243, 247, 252, 255))
    big = master.resize((200, 200), Image.LANCZOS)
    preview.alpha_composite(big, (40, 50))
    dark = Image.new("RGBA", (580, 260), (24, 28, 38, 255))
    preview.alpha_composite(dark, (280, 50))
    x = 310
    for name in ("online", "recovering", "offline", "starting"):
        ic = icons[name].resize((72, 72), Image.LANCZOS)
        preview.alpha_composite(ic, (x, 130))
        x += 130
    out = os.path.join(preview_dir, "android_icon_preview.png")
    preview.convert("RGB").save(out)
    print("ANDROID_ASSETS_OK", out)


if __name__ == "__main__":
    main()