# -*- coding: utf-8 -*-
"""Shared tray icon helpers: obvious status badge + Chinese labels."""
import os
from PIL import Image, ImageDraw

STATE_COLORS = {
    "online": (46, 204, 113, 255),
    "recovering": (245, 158, 11, 255),
    "offline": (231, 76, 60, 255),
    "starting": (148, 163, 184, 255),
    "unconfigured": (148, 163, 184, 255),
}
STATE_LABELS = {
    "online": "ONLINE",
    "recovering": "RECOVERING",
    "offline": "OFFLINE",
    "starting": "STARTING",
    "unconfigured": "CONFIG NEEDED",
}
STATE_LABELS_ZH = {
    "online": "在线",
    "recovering": "正在恢复",
    "offline": "已断开",
    "starting": "启动中",
    "unconfigured": "未配置账号",
}


def categorize_status(text):
    s = str(text or "").lower()
    if "config" in s or "unconfigured" in s:
        return "unconfigured"
    if "online" in s:
        return "online"
    if "recover" in s:
        return "recovering"
    if "offline" in s or "fail" in s:
        return "offline"
    return "starting"


def state_label(state):
    return STATE_LABELS.get(state, "STARTING")


def state_label_zh(state):
    return STATE_LABELS_ZH.get(state, "启动中")


def load_icon(resource_dir, fallback_color=(20, 92, 190, 255)):
    path = os.path.join(resource_dir, "assets", "app_icon.ico")
    try:
        return Image.open(path).convert("RGBA")
    except Exception:
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([10, 10, 246, 246], radius=56, fill=fallback_color)
        return img


def _draw_exclamation(draw, cx, cy, radius, color=(255, 255, 255, 255)):
    bar_w = max(4, int(radius * 0.30))
    bar_h = int(radius * 1.05)
    draw.rounded_rectangle(
        [cx - bar_w // 2, cy - int(radius * 0.62), cx + bar_w // 2,
         cy - int(radius * 0.62) + bar_h],
        radius=bar_w // 2,
        fill=color,
    )
    dot_r = max(3, int(radius * 0.20))
    dot_cy = cy + int(radius * 0.60)
    draw.ellipse([cx - dot_r, dot_cy - dot_r, cx + dot_r, dot_cy + dot_r], fill=color)


def with_status_dot(base_icon, state):
    """Return base_icon with a status indicator.

    online/starting keep the small bottom-right dot.  offline/recovering get
    a thick full-icon ring plus a much larger badge so a disconnect is obvious
    even at 16x16 tray size.  unconfigured gets a gray ring (no alarm).
    """
    img = base_icon.copy().convert("RGBA")
    if img.size != (256, 256):
        img = img.resize((256, 256), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    color = STATE_COLORS.get(state, STATE_COLORS["starting"])
    size = 256

    if state in ("offline", "recovering"):
        ring_w = 22
        d.rounded_rectangle(
            [3, 3, size - 4, size - 4],
            radius=60,
            outline=color,
            width=ring_w,
        )
        cx, cy = int(size * 0.74), int(size * 0.74)
        dot_r = int(size * 0.185)
        rim = int(size * 0.040)
        d.ellipse(
            [cx - dot_r - rim, cy - dot_r - rim, cx + dot_r + rim, cy + dot_r + rim],
            fill=(255, 255, 255, 255),
        )
        d.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=color)
        if state == "offline":
            _draw_exclamation(d, cx, cy, dot_r)
        else:
            # Three white dots: clearly different from the offline "!" badge.
            r = max(4, int(dot_r * 0.19))
            for dx in (-int(dot_r * 0.48), 0, int(dot_r * 0.48)):
                d.ellipse([cx + dx - r, cy - r, cx + dx + r, cy + r], fill=(255, 255, 255, 255))
        return img

    if state == "unconfigured":
        d.rounded_rectangle(
            [4, 4, size - 5, size - 5],
            radius=58,
            outline=color,
            width=14,
        )
    cx, cy = int(size * 0.76), int(size * 0.76)
    dot_r = int(size * 0.105)
    rim = int(size * 0.035)
    d.ellipse(
        [cx - dot_r - rim, cy - dot_r - rim, cx + dot_r + rim, cy + dot_r + rim],
        fill=(255, 255, 255, 255),
    )
    d.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=color)
    return img