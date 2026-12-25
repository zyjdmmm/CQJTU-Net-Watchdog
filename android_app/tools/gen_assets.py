# -*- coding: utf-8 -*-
"""Generate Android launcher icons and notification status icons (ASCII output only)."""
import math
import os
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "res")


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def draw_arrows(size, color=(255, 255, 255, 255)):
    """Return RGBA layer with two white circular arrows + green status dot."""
    ss = 4
    big = size * ss
    layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx = cy = big / 2.0
    radius = big * 0.268
    bbox = (cx - radius, cy - radius, cx + radius, cy + radius)
    width = int(big * 0.060)
    arc_r = radius

    def endpoint(angle_deg):
        rad = math.radians(angle_deg)
        return (cx + arc_r * math.cos(rad), cy + arc_r * math.sin(rad))

    def arrow_head(angle_deg, length, half_w):
        rad = math.radians(angle_deg)
        px, py = cx + arc_r * math.cos(rad), cy + arc_r * math.sin(rad)
        tx, ty = -math.sin(rad), math.cos(rad)  # clockwise tangent
        nx, ny = math.cos(rad), math.sin(rad)
        tip = (px + tx * length, py + ty * length)
        left = (px - tx * length * 0.25 + nx * half_w, py - ty * length * 0.25 + ny * half_w)
        right = (px - tx * length * 0.25 - nx * half_w, py - ty * length * 0.25 - ny * half_w)
        d.polygon([tip, left, right], fill=color)

    # Top arc sweeping clockwise to the right
    d.arc(bbox, start=205, end=322, fill=color, width=width)
    arrow_head(322, big * 0.082, big * 0.056)
    # Bottom arc sweeping clockwise to the left
    d.arc(bbox, start=25, end=142, fill=color, width=width)
    arrow_head(142, big * 0.082, big * 0.056)

    # Rounded caps at arc starts
    for ang in (205, 25):
        x, y = endpoint(ang)
        rr = width / 2.0
        d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=color)

    # Green online dot at bottom-right, safely inside adaptive foreground safe zone.
    dot_cx, dot_cy = big * 0.635, big * 0.635
    dot_r = big * 0.078
    ring_r = big * 0.100
    d.ellipse((dot_cx - ring_r, dot_cy - ring_r, dot_cx + ring_r, dot_cy + ring_r), fill=(255, 255, 255, 255))
    d.ellipse((dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r), fill=(34, 197, 94, 255))
    return layer.resize((size, size), Image.LANCZOS)


def rounded_bg(size):
    ss = 2
    big = size * ss
    grad = Image.new("RGB", (big, big), (0, 0, 0))
    c1 = (37, 99, 235)
    c2 = (14, 165, 164)
    px = grad.load()
    for y in range(big):
        for x in range(big):
            t = (x + y) / float(2 * (big - 1))
            px[x, y] = lerp(c1, c2, t)
    mask = Image.new("L", (big, big), 0)
    md = ImageDraw.Draw(mask)
    pad = int(big * 0.035)
    md.rounded_rectangle((pad, pad, big - pad, big - pad), radius=int(big * 0.225), fill=255)
    bg = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    bg.paste(grad, (0, 0), mask)
    return bg.resize((size, size), Image.LANCZOS)


def make_launcher_master():
    size = 1024
    bg = rounded_bg(size)
    fg = draw_arrows(size)
    out = Image.alpha_composite(bg, fg)
    return out, fg


def save_launcher():
    master, fg = make_launcher_master()
    # Adaptive foreground at 108dp = 432px for xxxhdpi
    fg432 = fg.resize((432, 432), Image.LANCZOS)
    fg432.save(os.path.join(RES, "drawable-xxxhdpi", "ic_launcher_fg.png"))
    sizes = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for name, px in sizes.items():
        folder = os.path.join(RES, "mipmap-" + name)
        master.resize((px, px), Image.LANCZOS).save(os.path.join(folder, "ic_launcher.png"))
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