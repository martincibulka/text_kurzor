import ctypes
from ctypes import wintypes
import hashlib
import json
import math
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zlib
import tkinter as tk
from tkinter import ttk, colorchooser, filedialog, messagebox, font as tkfont

# ============================================================================
# Win32 API konštanty, AppUserModelID (pre vlastnú ikonu v Taskbare) a DPI
# ============================================================================
try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("antigravity.kurzortext.hadik.1")
except Exception:
    pass

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-Monitor DPI Aware
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

# Nastavenie 64-bit typov pre ctypes
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.UINT
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def get_cursor_pos():
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def get_virtual_screen_rect():
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if w <= 0 or h <= 0:
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
    return x, y, w, h


def hsv_to_hex(h, s, v):
    """Prevod HSV (0..1) na #RRGGBB."""
    h = h % 1.0
    i = int(h * 6.0)
    f = (h * 6.0) - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    i = i % 6
    if i == 0:
        r, g, b = v, t, p
    elif i == 1:
        r, g, b = q, v, p
    elif i == 2:
        r, g, b = p, v, t
    elif i == 3:
        r, g, b = p, q, v
    elif i == 4:
        r, g, b = t, p, v
    else:
        r, g, b = v, p, q
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


# ============================================================================
# Konfigurácia a generovanie vlastnej ikonky (kurzor + písmenká v pozadí)
# ============================================================================
APP_NAME = "text_kurzor"
APP_VERSION = "1.1.1"
GITHUB_REPO = "martincibulka/text_kurzor"
GITHUB_LATEST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
if getattr(sys, "frozen", False):
    RESOURCE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    DATA_DIR = os.path.join(
        os.environ.get("APPDATA") or os.path.expanduser("~"),
        APP_NAME,
    )
    os.makedirs(DATA_DIR, exist_ok=True)
else:
    RESOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = RESOURCE_DIR

BASE_DIR = DATA_DIR
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
_res_ico = os.path.join(RESOURCE_DIR, "kurzor_ikona.ico")
_res_png = os.path.join(RESOURCE_DIR, "kurzor_ikona.png")
ICON_PATH = _res_ico if os.path.exists(_res_ico) else os.path.join(DATA_DIR, "kurzor_ikona.ico")
PNG_ICON_PATH = _res_png if os.path.exists(_res_png) else os.path.join(DATA_DIR, "kurzor_ikona.png")


def ensure_icon_files():
    """Vygeneruje .ico a .png ikonku (kurzor s písmenkami A, B, C v pozadí), ak ešte neexistujú."""
    if os.path.exists(ICON_PATH) and os.path.exists(PNG_ICON_PATH):
        return

    MASTER = 128
    buf = [[(0.0, 0.0, 0.0, 0.0) for _ in range(MASTER)] for _ in range(MASTER)]

    def blend_pixel(x, y, r, g, b, a):
        if 0 <= x < MASTER and 0 <= y < MASTER and a > 0.0:
            br, bg, bb, ba = buf[y][x]
            alpha = max(0.0, min(1.0, a / 255.0))
            inv = 1.0 - alpha
            out_a = alpha + (ba / 255.0) * inv
            if out_a > 1e-5:
                out_r = (r * alpha + br * (ba / 255.0) * inv) / out_a
                out_g = (g * alpha + bg * (ba / 255.0) * inv) / out_a
                out_b = (b * alpha + bb * (ba / 255.0) * inv) / out_a
                buf[y][x] = (out_r, out_g, out_b, out_a * 255.0)

    # 1. Zaoblený tmavý podklad s tyrkysovým lemom
    cx, cy = MASTER / 2.0, MASTER / 2.0
    half, radius = 56.0, 24.0
    for y in range(MASTER):
        for x in range(MASTER):
            dx = max(0.0, abs(x + 0.5 - cx) - (half - radius))
            dy = max(0.0, abs(y + 0.5 - cy) - (half - radius))
            dist = math.hypot(dx, dy) - radius
            if dist < 1.5:
                cov = max(0.0, min(1.0, 0.5 - dist))
                t = (x + y) / (2.0 * MASTER)
                bg_r, bg_g, bg_b = 18.0 + 14.0 * t, 22.0 + 18.0 * t, 42.0 + 30.0 * t
                border = max(0.0, 1.0 - abs(dist + 2.2) / 2.2)
                r = bg_r * (1.0 - border * 0.7)
                g = bg_g * (1.0 - border * 0.7) + 229.0 * (border * 0.7)
                b = bg_b * (1.0 - border * 0.7) + 255.0 * (border * 0.7)
                blend_pixel(x, y, r, g, b, cov * 255.0)

    def draw_capsule(x1, y1, x2, y2, thickness, r, g, b, a=255.0):
        pad = int(thickness + 3)
        min_x, max_x = max(0, int(min(x1, x2) - pad)), min(MASTER - 1, int(max(x1, x2) + pad))
        min_y, max_y = max(0, int(min(y1, y2) - pad)), min(MASTER - 1, int(max(y1, y2) + pad))
        vx, vy = x2 - x1, y2 - y1
        l2 = vx * vx + vy * vy
        for py in range(min_y, max_y + 1):
            for px in range(min_x, max_x + 1):
                if l2 < 1e-6:
                    d = math.hypot(px + 0.5 - x1, py + 0.5 - y1)
                else:
                    t = max(0.0, min(1.0, ((px + 0.5 - x1) * vx + (py + 0.5 - y1) * vy) / l2))
                    d = math.hypot(px + 0.5 - (x1 + t * vx), py + 0.5 - (y1 + t * vy))
                cov = max(0.0, min(1.0, thickness - d + 0.5))
                if cov > 0.0:
                    blend_pixel(px, py, r, g, b, a * cov)

    def draw_arc(acx, acy, rad, start_deg, end_deg, thickness, r, g, b, a=255.0):
        steps = 36
        a1, a2 = math.radians(start_deg), math.radians(end_deg)
        for i in range(steps):
            t1 = a1 + (a2 - a1) * (i / steps)
            t2 = a1 + (a2 - a1) * ((i + 1) / steps)
            draw_capsule(
                acx + math.cos(t1) * rad, acy + math.sin(t1) * rad,
                acx + math.cos(t2) * rad, acy + math.sin(t2) * rad,
                thickness, r, g, b, a
            )

    # 2. Písmenká v pozadí (C, B, A)
    c_x, c_y = 95.0, 92.0
    draw_arc(c_x, c_y + 2, 11.5, 45, 315, 4.2, 8, 10, 18, 180)
    draw_arc(c_x, c_y, 11.5, 45, 315, 3.6, 255, 105, 220, 235)

    bx, by = 82.0, 56.0
    draw_capsule(bx - 7, by - 12, bx - 7, by + 16, 4.2, 8, 10, 18, 190)
    draw_arc(bx - 2, by - 5, 7.0, -90, 90, 4.0, 8, 10, 18, 190)
    draw_arc(bx - 1, by + 9, 7.5, -90, 90, 4.0, 8, 10, 18, 190)
    draw_capsule(bx - 7, by - 14, bx - 7, by + 14, 3.6, 255, 209, 102, 245)
    draw_capsule(bx - 7, by - 14, bx - 1, by - 14, 3.4, 255, 209, 102, 245)
    draw_capsule(bx - 7, by, bx, by, 3.4, 255, 209, 102, 245)
    draw_capsule(bx - 7, by + 14, bx, by + 14, 3.4, 255, 209, 102, 245)
    draw_arc(bx - 1, by - 7, 7.0, -90, 90, 3.5, 255, 209, 102, 245)
    draw_arc(bx, by + 7, 7.2, -90, 90, 3.5, 255, 209, 102, 245)

    ax, ay = 58.0, 38.0
    draw_capsule(ax, ay - 16, ax - 14, ay + 22, 5.5, 6, 8, 16, 210)
    draw_capsule(ax, ay - 16, ax + 14, ay + 22, 5.5, 6, 8, 16, 210)
    draw_capsule(ax - 9, ay + 9, ax + 9, ay + 9, 4.8, 6, 8, 16, 210)
    draw_capsule(ax, ay - 19, ax - 14, ay + 19, 4.5, 0, 229, 255, 255)
    draw_capsule(ax, ay - 19, ax + 14, ay + 19, 4.5, 0, 229, 255, 255)
    draw_capsule(ax - 9, ay + 6, ax + 9, ay + 6, 4.0, 0, 229, 255, 255)

    # 3. Kurzor myši v popredí
    cursor_poly = [
        (22.0, 18.0), (22.0, 88.0), (38.0, 73.0),
        (50.0, 100.0), (61.0, 95.0), (49.0, 68.0), (71.0, 68.0),
    ]

    def point_in_poly_dist(px, py, poly):
        inside = False
        n = len(poly)
        min_d = 1e9
        j = n - 1
        for i in range(n):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
                inside = not inside
            vx, vy = xj - xi, yj - yi
            l2 = vx * vx + vy * vy
            t = max(0.0, min(1.0, ((px - xi) * vx + (py - yi) * vy) / (l2 + 1e-12)))
            d = math.hypot(px - (xi + t * vx), py - (yi + t * vy))
            if d < min_d:
                min_d = d
            j = i
        return min_d if inside else -min_d

    for y in range(10, 112):
        for x in range(12, 85):
            d_sh = point_in_poly_dist(x + 0.5 - 4.0, y + 0.5 - 4.0, cursor_poly)
            if d_sh > -3.5:
                blend_pixel(x, y, 4, 6, 14, max(0.0, min(1.0, (d_sh + 3.5) / 5.0)) * 190.0)
            d = point_in_poly_dist(x + 0.5, y + 0.5, cursor_poly)
            if d > -3.2:
                blend_pixel(x, y, 15, 20, 35, max(0.0, min(1.0, d + 3.2)) * 255.0)
            if d > 0.0:
                t_c = max(0.0, min(1.0, (x - 22.0) / 55.0))
                blend_pixel(x, y, 255.0 - t_c * 20.0, 255.0 - t_c * 5.0, 255.0, max(0.0, min(1.0, d)) * 255.0)

    def downsample(target_size):
        scale = MASTER // target_size
        out = []
        for ty in range(target_size):
            row = []
            for tx in range(target_size):
                sr = sg = sb = sa = 0.0
                for sy in range(ty * scale, (ty + 1) * scale):
                    for sx in range(tx * scale, (tx + 1) * scale):
                        r, g, b, a = buf[sy][sx]
                        alpha = a / 255.0
                        sr += r * alpha
                        sg += g * alpha
                        sb += b * alpha
                        sa += alpha
                avg_a = sa / (scale * scale)
                if avg_a > 1e-4:
                    row.append((
                        int(max(0, min(255, round(sr / sa)))),
                        int(max(0, min(255, round(sg / sa)))),
                        int(max(0, min(255, round(sb / sa)))),
                        int(max(0, min(255, round(avg_a * 255.0)))),
                    ))
                else:
                    row.append((0, 0, 0, 0))
            out.append(row)
        return out

    # Uloženie .ico súboru
    sizes = [64, 48, 32, 16]
    images_data = []
    for sz in sizes:
        img = downsample(sz)
        xor_bytes = bytearray()
        for y in range(sz - 1, -1, -1):
            for x in range(sz):
                r, g, b, a = img[y][x]
                xor_bytes.extend((b, g, r, a))
        and_row_bytes = ((sz + 31) // 32) * 4
        and_bytes = bytearray()
        for y in range(sz - 1, -1, -1):
            row_bits = bytearray(and_row_bytes)
            for x in range(sz):
                if img[y][x][3] < 16:
                    row_bits[x // 8] |= (1 << (7 - (x % 8)))
            and_bytes.extend(row_bits)
        bmi_header = struct.pack(
            "<IIIHHIIIIII", 40, sz, sz * 2, 1, 32, 0, len(xor_bytes) + len(and_bytes), 0, 0, 0, 0
        )
        images_data.append((sz, bmi_header + xor_bytes + and_bytes))

    ico_header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    dir_entries, payloads = bytearray(), bytearray()
    for sz, data in images_data:
        dir_entries.extend(struct.pack("<BBBBHHII", sz, sz, 0, 0, 1, 32, len(data), offset))
        payloads.extend(data)
        offset += len(data)
    with open(ICON_PATH, "wb") as f:
        f.write(ico_header + dir_entries + payloads)

    # Uloženie 42x42 PNG pre hlavičku okna nastavení
    img32 = downsample(32)
    raw_rows = bytearray()
    for y in range(32):
        raw_rows.append(0)
        for x in range(32):
            r, g, b, a = img32[y][x]
            raw_rows.extend((r, g, b, a))

    def png_chunk(chunk_type, data):
        c = chunk_type + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 32, 32, 8, 6, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(bytes(raw_rows), 9))
        + png_chunk(b"IEND", b"")
    )
    with open(PNG_ICON_PATH, "wb") as f:
        f.write(png_bytes)


# ============================================================================
# Generátor farebných obrázkov (Srdiečka, Smajlíky, Motýle, Hviezdičky, Kvietky...)
# ============================================================================
def tapered_seg_dist(px, py, x1, y1, r1, x2, y2, r2):
    vx, vy = x2 - x1, y2 - y1
    l2 = vx * vx + vy * vy
    if l2 < 1e-6:
        return math.hypot(px - x1, py - y1) - r1
    t = max(0.0, min(1.0, ((px - x1) * vx + (py - y1) * vy) / l2))
    proj_x = x1 + t * vx
    proj_y = y1 + t * vy
    r = r1 + t * (r2 - r1)
    return math.hypot(px - proj_x, py - proj_y) - r


def render_sprite_rgba(kind, variant=0, size=32, frame=0):
    """Vykreslí hladký 2x supersamplovaný farebný obrázok (sprite) a vráti PNG bajty."""
    SS = 2
    W = size * SS
    H = size * SS
    buf = [[(0.0, 0.0, 0.0, 0.0) for _ in range(W)] for _ in range(H)]

    def blend(px, py, r, g, b, a):
        if 0 <= px < W and 0 <= py < H and a > 0.5:
            br, bg, bb, ba = buf[py][px]
            alpha = max(0.0, min(1.0, a / 255.0))
            inv = 1.0 - alpha
            out_a = alpha + (ba / 255.0) * inv
            if out_a > 1e-5:
                nr = (r * alpha + br * (ba / 255.0) * inv) / out_a
                ng = (g * alpha + bg * (ba / 255.0) * inv) / out_a
                nb = (b * alpha + bb * (ba / 255.0) * inv) / out_a
                buf[py][px] = (nr, ng, nb, out_a * 255.0)

    def draw_circle(cx, cy, rad, r, g, b, a=255.0):
        x0, x1 = max(0, int(cx - rad - 2)), min(W - 1, int(cx + rad + 2))
        y0, y1 = max(0, int(cy - rad - 2)), min(H - 1, int(cy + rad + 2))
        for py in range(y0, y1 + 1):
            for px in range(x0, x1 + 1):
                d = math.hypot(px + 0.5 - cx, py + 0.5 - cy)
                cov = max(0.0, min(1.0, rad - d + 0.5))
                if cov > 0.0:
                    blend(px, py, r, g, b, a * cov)

    def draw_capsule(x1, y1, x2, y2, th, r, g, b, a=255.0):
        pad = int(th + 2)
        min_x, max_x = max(0, int(min(x1, x2) - pad)), min(W - 1, int(max(x1, x2) + pad))
        min_y, max_y = max(0, int(min(y1, y2) - pad)), min(H - 1, int(max(y1, y2) + pad))
        vx, vy = x2 - x1, y2 - y1
        l2 = vx * vx + vy * vy
        for py in range(min_y, max_y + 1):
            for px in range(min_x, max_x + 1):
                if l2 < 1e-6:
                    d = math.hypot(px + 0.5 - x1, py + 0.5 - y1)
                else:
                    t = max(0.0, min(1.0, ((px + 0.5 - x1) * vx + (py + 0.5 - y1) * vy) / l2))
                    d = math.hypot(px + 0.5 - (x1 + t * vx), py + 0.5 - (y1 + t * vy))
                cov = max(0.0, min(1.0, th - d + 0.5))
                if cov > 0.0:
                    blend(px, py, r, g, b, a * cov)

    def poly_signed_dist(px, py, pts):
        inside = False
        n = len(pts)
        min_d = 1e9
        j = n - 1
        for i in range(n):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
                inside = not inside
            vx, vy = xj - xi, yj - yi
            l2 = vx * vx + vy * vy
            t = max(0.0, min(1.0, ((px - xi) * vx + (py - yi) * vy) / (l2 + 1e-12)))
            d = math.hypot(px - (xi + t * vx), py - (yi + t * vy))
            if d < min_d:
                min_d = d
            j = i
        return min_d if inside else -min_d

    def draw_poly_filled(pts, color_fn, outline_a=245.0):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        pad = int(3.0 * scale + 2)
        x0, x1 = max(0, int(min(xs)) - pad), min(W - 1, int(max(xs)) + pad)
        y0, y1 = max(0, int(min(ys)) - pad), min(H - 1, int(max(ys)) + pad)
        for py in range(y0, y1 + 1):
            for px in range(x0, x1 + 1):
                d = poly_signed_dist(px + 0.5, py + 0.5, pts)
                if d > -2.4 * scale:
                    cov_o = max(0.0, min(1.0, (d + 2.4 * scale) / max(1.0, scale)))
                    blend(px, py, 18, 18, 30, cov_o * outline_a)
                if d > -0.3 * scale:
                    cov_i = max(0.0, min(1.0, (d + 0.3 * scale) / max(1.0, scale)))
                    r, g, b = color_fn(px + 0.5, py + 0.5)
                    blend(px, py, r, g, b, cov_i * 255.0)

    cx, cy = W / 2.0, H / 2.0
    scale = W / 64.0

    if kind == "heart":
        palettes = [
            ((255, 50, 95), (195, 10, 50)),     # 0: červené
            ((255, 115, 195), (210, 35, 130)),  # 1: ružové
            ((255, 210, 45), (225, 120, 10)),   # 2: zlaté
            ((0, 235, 255), (0, 125, 210)),     # 3: tyrkysové
            ((190, 110, 255), (110, 30, 200)),  # 4: fialové
            ((55, 240, 135), (15, 155, 75)),    # 5: zelené
        ]
        c_top, c_bot = palettes[variant % len(palettes)]
        pulse = 1.0 + 0.05 * math.sin(frame * math.pi / 2.0)
        s = scale * pulse

        lx, ly = cx - 9.2 * s, cy - 6.5 * s
        rx, ry = cx + 9.2 * s, cy - 6.5 * s
        bx, by = cx, cy + 16.5 * s
        r_top, r_bot = 12.2 * s, 2.2 * s

        for py in range(H):
            for px in range(W):
                d1 = tapered_seg_dist(px + 0.5, py + 0.5, lx, ly, r_top, bx, by, r_bot)
                d2 = tapered_seg_dist(px + 0.5, py + 0.5, rx, ry, r_top, bx, by, r_bot)
                d = min(d1, d2)
                if d < 2.5 * scale:
                    cov_o = max(0.0, min(1.0, (2.5 * scale - d) / max(1.0, scale)))
                    blend(px, py, 16, 14, 24, cov_o * 250.0)
                if d < 0.0:
                    cov_i = max(0.0, min(1.0, -d / max(1.0, scale)))
                    t_grad = max(0.0, min(1.0, py / H))
                    r = c_top[0] * (1 - t_grad) + c_bot[0] * t_grad
                    g = c_top[1] * (1 - t_grad) + c_bot[1] * t_grad
                    b = c_top[2] * (1 - t_grad) + c_bot[2] * t_grad
                    blend(px, py, r, g, b, cov_i * 255.0)

        draw_circle(cx - 10.5 * s, cy - 9.0 * s, 3.6 * s, 255, 255, 255, 200)
        draw_circle(cx - 13.5 * s, cy - 4.2 * s, 1.8 * s, 255, 255, 255, 145)

    elif kind == "smiley":
        rad = 24.0 * scale
        draw_circle(cx, cy, rad + 2.4 * scale, 16, 16, 26, 250)
        for py in range(H):
            for px in range(W):
                d = math.hypot(px + 0.5 - cx, py + 0.5 - cy)
                cov = max(0.0, min(1.0, rad - d + 0.5))
                if cov > 0.0:
                    t = max(0.0, min(1.0, (py - (cy - rad)) / (2.0 * rad)))
                    blend(px, py, 255.0, 235.0 * (1.0 - t) + 175.0 * t, 75.0 * (1.0 - t) + 15.0 * t, cov * 255.0)

        draw_capsule(cx - 9 * scale, cy - 16 * scale, cx + 5 * scale, cy - 18 * scale, 2.2 * scale, 255, 255, 240, 140)
        draw_circle(cx - 13 * scale, cy + 4 * scale, 4.2 * scale, 255, 105, 125, 150)
        draw_circle(cx + 13 * scale, cy + 4 * scale, 4.2 * scale, 255, 105, 125, 150)

        expr = variant % 4
        if expr == 0:
            draw_circle(cx - 8.5 * scale, cy - 5 * scale, 3.2 * scale, 25, 25, 38, 255)
            draw_circle(cx + 8.5 * scale, cy - 5 * scale, 3.2 * scale, 25, 25, 38, 255)
            draw_circle(cx - 9.5 * scale, cy - 6.2 * scale, 1.1 * scale, 255, 255, 255, 230)
            draw_circle(cx + 7.5 * scale, cy - 6.2 * scale, 1.1 * scale, 255, 255, 255, 230)
        elif expr == 1:
            draw_circle(cx - 8.5 * scale, cy - 5 * scale, 3.2 * scale, 25, 25, 38, 255)
            draw_capsule(cx + 5 * scale, cy - 5 * scale, cx + 12 * scale, cy - 5 * scale, 2.0 * scale, 25, 25, 38, 255)
        elif expr == 2:
            draw_circle(cx - 8.5 * scale, cy - 5.5 * scale, 4.0 * scale, 255, 35, 80, 255)
            draw_circle(cx + 8.5 * scale, cy - 5.5 * scale, 4.0 * scale, 255, 35, 80, 255)
        else:
            draw_capsule(cx - 18 * scale, cy - 6 * scale, cx + 18 * scale, cy - 6 * scale, 1.8 * scale, 20, 22, 32, 255)
            draw_capsule(cx - 12 * scale, cy - 5 * scale, cx - 5 * scale, cy - 5 * scale, 4.5 * scale, 20, 22, 32, 255)
            draw_capsule(cx + 5 * scale, cy - 5 * scale, cx + 12 * scale, cy - 5 * scale, 4.5 * scale, 20, 22, 32, 255)

        for i in range(20):
            a1 = math.radians(22 + i * (136 / 20))
            a2 = math.radians(22 + (i + 1) * (136 / 20))
            r_sm = 11.5 * scale
            draw_capsule(
                cx + math.cos(a1) * r_sm, cy + 1.0 * scale + math.sin(a1) * r_sm * 0.85,
                cx + math.cos(a2) * r_sm, cy + 1.0 * scale + math.sin(a2) * r_sm * 0.85,
                2.3 * scale, 25, 25, 38, 255
            )

    elif kind == "butterfly":
        palettes = [
            ((0, 235, 255), (0, 105, 235)),
            ((255, 165, 30), (230, 50, 10)),
            ((255, 95, 205), (165, 25, 210)),
            ((65, 245, 155), (10, 150, 95)),
            ((255, 230, 65), (235, 130, 20)),
        ]
        c_inner, c_outer = palettes[variant % len(palettes)]
        flap_factors = [1.0, 0.72, 0.45, 0.72]
        flap = flap_factors[frame % len(flap_factors)]

        for side in (-1.0, 1.0):
            ux, uy = cx + side * 14.0 * scale * flap, cy - 7.5 * scale
            ur = 12.5 * scale
            lx, ly = cx + side * 10.5 * scale * flap, cy + 9.5 * scale
            lr = 9.5 * scale
            draw_capsule(cx, cy - 2 * scale, ux, uy, ur * 0.82 + 2.4 * scale, 18, 18, 28, 250)
            draw_capsule(cx, cy + 3 * scale, lx, ly, lr * 0.82 + 2.4 * scale, 18, 18, 28, 250)

        for side in (-1.0, 1.0):
            ux, uy = cx + side * 14.0 * scale * flap, cy - 7.5 * scale
            ur = 12.5 * scale
            lx, ly = cx + side * 10.5 * scale * flap, cy + 9.5 * scale
            lr = 9.5 * scale
            draw_capsule(cx, cy - 2 * scale, ux, uy, ur * 0.76, c_outer[0], c_outer[1], c_outer[2], 255)
            draw_circle(ux, uy, ur * 0.55, c_inner[0], c_inner[1], c_inner[2], 255)
            draw_circle(ux + side * 2.5 * scale * flap, uy - 2.0 * scale, 2.2 * scale, 255, 255, 255, 225)
            draw_capsule(cx, cy + 3 * scale, lx, ly, lr * 0.76, c_outer[0], c_outer[1], c_outer[2], 255)
            draw_circle(lx, ly, lr * 0.5, c_inner[0], c_inner[1], c_inner[2], 255)

        draw_capsule(cx, cy - 13 * scale, cx - 5.5 * scale, cy - 22 * scale, 1.3 * scale, 20, 20, 32, 245)
        draw_capsule(cx, cy - 13 * scale, cx + 5.5 * scale, cy - 22 * scale, 1.3 * scale, 20, 20, 32, 245)
        draw_capsule(cx, cy - 13 * scale, cx, cy + 15 * scale, 3.0 * scale, 20, 20, 32, 255)

    elif kind == "star":
        palettes = [
            ((255, 230, 65), (240, 150, 15)),
            ((80, 240, 255), (0, 160, 235)),
            ((255, 115, 210), (210, 35, 150)),
            ((190, 130, 255), (120, 50, 220)),
            ((120, 255, 150), (30, 190, 80)),
        ]
        c_in, c_out = palettes[variant % len(palettes)]
        r_outer = 25.0 * scale
        r_inner = 11.2 * scale
        pts = []
        for i in range(10):
            ang = math.radians(-90 + i * 36)
            r = r_outer if i % 2 == 0 else r_inner
            pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))

        def poly_dist(px, py):
            inside = False
            n = len(pts)
            min_d = 1e9
            j = n - 1
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
                    inside = not inside
                vx, vy = xj - xi, yj - yi
                l2 = vx * vx + vy * vy
                t = max(0.0, min(1.0, ((px - xi) * vx + (py - yi) * vy) / (l2 + 1e-12)))
                d = math.hypot(px - (xi + t * vx), py - (yi + t * vy))
                if d < min_d:
                    min_d = d
                j = i
            return min_d if inside else -min_d

        for py in range(H):
            for px in range(W):
                d = poly_dist(px + 0.5, py + 0.5)
                if d > -2.5 * scale:
                    cov_o = max(0.0, min(1.0, (d + 2.5 * scale) / max(1.0, scale)))
                    blend(px, py, 18, 18, 30, cov_o * 245.0)
                if d > -0.3 * scale:
                    cov_i = max(0.0, min(1.0, (d + 0.3 * scale) / max(1.0, scale)))
                    t = max(0.0, min(1.0, math.hypot(px + 0.5 - cx, py + 0.5 - cy) / r_outer))
                    r = c_in[0] * (1 - t) + c_out[0] * t
                    g = c_in[1] * (1 - t) + c_out[1] * t
                    b = c_in[2] * (1 - t) + c_out[2] * t
                    blend(px, py, r, g, b, cov_i * 255.0)

        draw_circle(cx - 3.5 * scale, cy - 4.5 * scale, 4.0 * scale, 255, 255, 255, 180)

    elif kind == "flower":
        palettes = [
            (255, 115, 185),
            (90, 210, 255),
            (195, 120, 255),
            (255, 160, 75),
        ]
        pr, pg, pb = palettes[variant % len(palettes)]
        pet_dist, pet_rad = 12.5 * scale, 10.0 * scale
        for i in range(5):
            ang = math.radians(-90 + i * 72)
            draw_circle(cx + math.cos(ang) * pet_dist, cy + math.sin(ang) * pet_dist, pet_rad + 2.2 * scale, 18, 18, 30, 245)
        for i in range(5):
            ang = math.radians(-90 + i * 72)
            px, py = cx + math.cos(ang) * pet_dist, cy + math.sin(ang) * pet_dist
            draw_circle(px, py, pet_rad, pr, pg, pb, 255)
            draw_circle(px - 2 * scale, py - 2 * scale, pet_rad * 0.45, min(255, pr + 40), min(255, pg + 40), min(255, pb + 40), 180)
        draw_circle(cx, cy, 8.5 * scale, 25, 22, 32, 240)
        draw_circle(cx, cy, 7.0 * scale, 255, 220, 45, 255)
        draw_circle(cx - 2 * scale, cy - 2 * scale, 2.5 * scale, 255, 255, 220, 200)

    elif kind == "flame":
        flicker = (frame % 3 - 1) * 1.5 * scale
        bx, by = cx, cy + 10.0 * scale
        tx, ty = cx + flicker, cy - 19.0 * scale
        for py in range(H):
            for px in range(W):
                d_out = tapered_seg_dist(px + 0.5, py + 0.5, bx, by, 14.5 * scale, tx, ty, 2.2 * scale)
                if d_out < 2.4 * scale:
                    cov = max(0.0, min(1.0, (2.4 * scale - d_out) / max(1.0, scale)))
                    blend(px, py, 18, 14, 24, cov * 245.0)
                if d_out < 0.0:
                    cov = max(0.0, min(1.0, -d_out / max(1.0, scale)))
                    t_y = max(0.0, min(1.0, (py - (cy - 20 * scale)) / (36 * scale)))
                    blend(px, py, 255, 55 + 110 * t_y, 15, cov * 255.0)
                d_mid = tapered_seg_dist(px + 0.5, py + 0.5, bx, by + 2 * scale, 9.2 * scale, tx, ty + 8 * scale, 1.5 * scale)
                if d_mid < 0.0:
                    cov = max(0.0, min(1.0, -d_mid / max(1.0, scale)))
                    blend(px, py, 255, 215, 35, cov * 255.0)
        draw_circle(cx, cy + 12.5 * scale, 5.2 * scale, 255, 255, 230, 255)

    elif kind == "paw":
        palettes = [(255, 120, 175), (0, 229, 255), (255, 205, 70)]
        pr, pg, pb = palettes[variant % len(palettes)]
        toes = [(-13, -6), (-4.5, -13), (4.5, -13), (13, -6)]
        draw_circle(cx, cy + 7 * scale, 12.5 * scale, 18, 18, 30, 245)
        for tx, ty in toes:
            draw_circle(cx + tx * scale, cy + ty * scale, 6.4 * scale, 18, 18, 30, 245)
        draw_circle(cx, cy + 7 * scale, 10.2 * scale, pr, pg, pb, 255)
        for tx, ty in toes:
            draw_circle(cx + tx * scale, cy + ty * scale, 4.4 * scale, pr, pg, pb, 255)
        draw_circle(cx - 3 * scale, cy + 4 * scale, 3.0 * scale, 255, 255, 255, 160)

    elif kind == "tree":
        # Kmeň stromčeka
        draw_capsule(cx, cy + 16 * scale, cx, cy + 23 * scale, 5.2 * scale, 18, 18, 28, 250)
        draw_capsule(cx, cy + 16 * scale, cx, cy + 23 * scale, 3.3 * scale, 130, 78, 38, 255)
        # 3 vrstvy zeleného ihličia zdola nahor
        tiers = [
            (cy - 1.0 * scale, cy + 16.5 * scale, 21.0 * scale, (35, 175, 85), (15, 105, 48)),
            (cy - 11.5 * scale, cy + 5.5 * scale, 16.5 * scale, (45, 195, 95), (20, 125, 58)),
            (cy - 21.5 * scale, cy - 4.5 * scale, 11.5 * scale, (65, 220, 115), (28, 145, 70)),
        ]
        for top_y, bot_y, half_w, c_top, c_bot in tiers:
            pts = [(cx, top_y), (cx + half_w, bot_y), (cx - half_w, bot_y)]
            span = max(1.0, bot_y - top_y)
            draw_poly_filled(
                pts,
                lambda px, py, ty=top_y, sp=span, ct=c_top, cb=c_bot: (
                    ct[0] + (cb[0] - ct[0]) * max(0.0, min(1.0, (py - ty) / sp)),
                    ct[1] + (cb[1] - ct[1]) * max(0.0, min(1.0, (py - ty) / sp)),
                    ct[2] + (cb[2] - ct[2]) * max(0.0, min(1.0, (py - ty) / sp)),
                ),
            )
        # Zlatá hviezdička na špici
        draw_circle(cx, cy - 22.0 * scale, 5.2 * scale, 18, 18, 28, 240)
        draw_circle(cx, cy - 22.0 * scale, 3.6 * scale, 255, 225, 65, 255)
        # Farebné vianočné gule (jemne blikajú podľa frame)
        ornaments = [
            (-5.0, -7.5, (255, 60, 85)),
            (4.5, -5.0, (255, 220, 60)),
            (-8.0, 2.5, (70, 225, 255)),
            (1.0, 2.0, (255, 105, 200)),
            (9.0, 3.5, (255, 75, 75)),
            (-11.0, 12.5, (255, 215, 65)),
            (0.5, 11.5, (85, 240, 255)),
            (11.0, 13.0, (255, 80, 120)),
        ]
        phase = frame % 2
        for idx, (ox, oy, (cr, cg, cb)) in enumerate(ornaments):
            lit = (idx + phase) % 2 == 0
            rr = 2.6 * scale if lit else 2.2 * scale
            draw_circle(cx + ox * scale, cy + oy * scale, rr + 1.0 * scale, 18, 18, 28, 210)
            draw_circle(cx + ox * scale, cy + oy * scale, rr, cr, cg, cb, 255)
            if lit:
                draw_circle(cx + (ox - 0.7) * scale, cy + (oy - 0.7) * scale, 0.9 * scale, 255, 255, 255, 220)

    elif kind == "snowflake":
        palettes = [
            ((195, 245, 255), (90, 205, 255)),
            ((230, 248, 255), (135, 215, 255)),
            ((210, 235, 255), (145, 180, 255)),
        ]
        c_core, c_tip = palettes[variant % len(palettes)]
        arm_len = 22.0 * scale
        # Tmavý obrys pre čitateľnosť na každom pozadí
        for k in range(6):
            ang = math.radians(k * 60 - 90)
            ca, sa = math.cos(ang), math.sin(ang)
            ex, ey = cx + ca * arm_len, cy + sa * arm_len
            draw_capsule(cx, cy, ex, ey, 3.4 * scale, 18, 24, 42, 245)
            for frac, br_len in ((0.48, 7.5 * scale), (0.75, 5.2 * scale)):
                bx, by = cx + ca * arm_len * frac, cy + sa * arm_len * frac
                for sgn in (-1, 1):
                    ba = ang + sgn * math.radians(48)
                    draw_capsule(bx, by, bx + math.cos(ba) * br_len, by + math.sin(ba) * br_len, 2.7 * scale, 18, 24, 42, 245)
        # Ľadová výplň
        for k in range(6):
            ang = math.radians(k * 60 - 90)
            ca, sa = math.cos(ang), math.sin(ang)
            ex, ey = cx + ca * arm_len, cy + sa * arm_len
            draw_capsule(cx, cy, ex, ey, 1.8 * scale, c_tip[0], c_tip[1], c_tip[2], 255)
            for frac, br_len in ((0.48, 7.5 * scale), (0.75, 5.2 * scale)):
                bx, by = cx + ca * arm_len * frac, cy + sa * arm_len * frac
                for sgn in (-1, 1):
                    ba = ang + sgn * math.radians(48)
                    draw_capsule(bx, by, bx + math.cos(ba) * br_len, by + math.sin(ba) * br_len, 1.3 * scale, c_core[0], c_core[1], c_core[2], 255)
        draw_circle(cx, cy, 4.8 * scale, c_core[0], c_core[1], c_core[2], 255)
        draw_circle(cx, cy, 2.4 * scale, 255, 255, 255, 245)

    elif kind == "gift":
        palettes = [
            ((235, 45, 70), (175, 20, 42), (255, 215, 55)),    # červený so zlatou stuhou
            ((35, 175, 90), (18, 120, 58), (255, 215, 65)),    # zelený so zlatou stuhou
            ((45, 145, 245), (25, 95, 190), (255, 225, 90)),   # modrý so zlatou stuhou
            ((180, 75, 235), (120, 35, 175), (255, 215, 70)),  # fialový so zlatou stuhou
        ]
        c_top, c_bot, c_rib = palettes[variant % len(palettes)]
        # Krabica darčeka
        box_pts = [
            (cx - 17 * scale, cy - 9 * scale),
            (cx + 17 * scale, cy - 9 * scale),
            (cx + 17 * scale, cy + 20 * scale),
            (cx - 17 * scale, cy + 20 * scale),
        ]
        draw_poly_filled(
            box_pts,
            lambda px, py: (
                c_top[0] + (c_bot[0] - c_top[0]) * max(0.0, min(1.0, (py - (cy - 9 * scale)) / (29 * scale))),
                c_top[1] + (c_bot[1] - c_top[1]) * max(0.0, min(1.0, (py - (cy - 9 * scale)) / (29 * scale))),
                c_top[2] + (c_bot[2] - c_top[2]) * max(0.0, min(1.0, (py - (cy - 9 * scale)) / (29 * scale))),
            ),
        )
        # Veko darčeka
        lid_pts = [
            (cx - 19 * scale, cy - 11 * scale),
            (cx + 19 * scale, cy - 11 * scale),
            (cx + 19 * scale, cy - 3 * scale),
            (cx - 19 * scale, cy - 3 * scale),
        ]
        draw_poly_filled(lid_pts, lambda px, py: c_top)
        # Stuhy
        draw_capsule(cx, cy - 10 * scale, cx, cy + 19 * scale, 3.2 * scale, c_rib[0], c_rib[1], c_rib[2], 255)
        draw_capsule(cx - 16 * scale, cy + 6 * scale, cx + 16 * scale, cy + 6 * scale, 2.8 * scale, c_rib[0], c_rib[1], c_rib[2], 255)
        # Mašľa navrchu
        draw_capsule(cx - 2 * scale, cy - 13 * scale, cx - 10 * scale, cy - 20 * scale, 4.6 * scale, 18, 18, 30, 240)
        draw_capsule(cx + 2 * scale, cy - 13 * scale, cx + 10 * scale, cy - 20 * scale, 4.6 * scale, 18, 18, 30, 240)
        draw_capsule(cx - 2 * scale, cy - 13 * scale, cx - 10 * scale, cy - 20 * scale, 3.0 * scale, c_rib[0], c_rib[1], c_rib[2], 255)
        draw_capsule(cx + 2 * scale, cy - 13 * scale, cx + 10 * scale, cy - 20 * scale, 3.0 * scale, c_rib[0], c_rib[1], c_rib[2], 255)
        draw_circle(cx, cy - 13 * scale, 3.2 * scale, c_rib[0], c_rib[1], c_rib[2], 255)

    elif kind == "snowman":
        # Obrys tela a hlavy
        draw_circle(cx, cy + 11 * scale, 14.5 * scale, 18, 22, 36, 245)
        draw_circle(cx, cy - 6 * scale, 11.0 * scale, 18, 22, 36, 245)
        # Biela výplň
        draw_circle(cx, cy + 11 * scale, 12.2 * scale, 232, 242, 255, 255)
        draw_circle(cx - 2 * scale, cy + 9 * scale, 9.2 * scale, 255, 255, 255, 255)
        draw_circle(cx, cy - 6 * scale, 8.8 * scale, 236, 245, 255, 255)
        draw_circle(cx - 1.5 * scale, cy - 7.5 * scale, 6.8 * scale, 255, 255, 255, 255)
        # Červený šál
        draw_capsule(cx - 8 * scale, cy + 1.5 * scale, cx + 8 * scale, cy + 1.5 * scale, 2.8 * scale, 225, 40, 60, 255)
        draw_capsule(cx + 4 * scale, cy + 2 * scale, cx + 7.5 * scale, cy + 10.5 * scale, 2.3 * scale, 200, 30, 50, 255)
        # Klobúk
        draw_capsule(cx - 11 * scale, cy - 13.5 * scale, cx + 11 * scale, cy - 13.5 * scale, 2.4 * scale, 22, 24, 34, 255)
        hat_pts = [
            (cx - 6.8 * scale, cy - 24 * scale),
            (cx + 6.8 * scale, cy - 24 * scale),
            (cx + 7.5 * scale, cy - 14 * scale),
            (cx - 7.5 * scale, cy - 14 * scale),
        ]
        draw_poly_filled(hat_pts, lambda px, py: (32, 34, 48))
        draw_capsule(cx - 6.5 * scale, cy - 15.8 * scale, cx + 6.5 * scale, cy - 15.8 * scale, 1.4 * scale, 225, 45, 65, 255)
        # Očká, gombíky a mrkvový nos
        draw_circle(cx - 3.2 * scale, cy - 8.2 * scale, 1.4 * scale, 20, 22, 32, 255)
        draw_circle(cx + 3.2 * scale, cy - 8.2 * scale, 1.4 * scale, 20, 22, 32, 255)
        draw_capsule(cx, cy - 5.8 * scale, cx + 7.0 * scale, cy - 4.8 * scale, 1.5 * scale, 255, 135, 25, 255)
        draw_circle(cx, cy + 9.0 * scale, 1.5 * scale, 25, 28, 38, 255)
        draw_circle(cx, cy + 14.5 * scale, 1.5 * scale, 25, 28, 38, 255)

    elif kind == "santa_hat":
        # Zahnutá červená čiapka
        for py in range(H):
            for px in range(W):
                d1 = tapered_seg_dist(px + 0.5, py + 0.5, cx - 2 * scale, cy + 7 * scale, 15.5 * scale, cx + 1 * scale, cy - 15 * scale, 6.5 * scale)
                d2 = tapered_seg_dist(px + 0.5, py + 0.5, cx + 1 * scale, cy - 15 * scale, 6.5 * scale, cx + 17 * scale, cy - 4 * scale, 2.2 * scale)
                d = min(d1, d2)
                if d < 2.4 * scale:
                    cov_o = max(0.0, min(1.0, (2.4 * scale - d) / max(1.0, scale)))
                    blend(px, py, 18, 18, 28, cov_o * 245.0)
                if d < 0.0:
                    cov_i = max(0.0, min(1.0, -d / max(1.0, scale)))
                    t = max(0.0, min(1.0, py / H))
                    blend(px, py, 240 - 35 * t, 38 - 14 * t, 55 - 15 * t, cov_i * 255.0)
        # Biely kožúškový lem dole + brmbolec
        draw_capsule(cx - 17 * scale, cy + 11 * scale, cx + 13 * scale, cy + 11 * scale, 7.2 * scale, 18, 20, 32, 245)
        draw_capsule(cx - 17 * scale, cy + 11 * scale, cx + 13 * scale, cy + 11 * scale, 5.2 * scale, 245, 248, 255, 255)
        draw_circle(cx + 18 * scale, cy - 2 * scale, 6.2 * scale, 18, 20, 32, 245)
        draw_circle(cx + 18 * scale, cy - 2 * scale, 4.4 * scale, 250, 252, 255, 255)

    elif kind == "bell":
        # Srdce zvonca dole
        draw_circle(cx, cy + 16.5 * scale, 5.4 * scale, 18, 18, 28, 245)
        draw_circle(cx, cy + 16.5 * scale, 3.6 * scale, 230, 155, 25, 255)
        # Zlaté telo zvonca
        for py in range(H):
            for px in range(W):
                d_body = tapered_seg_dist(px + 0.5, py + 0.5, cx, cy - 12 * scale, 9.5 * scale, cx, cy + 9 * scale, 16.0 * scale)
                if d_body < 2.4 * scale:
                    cov_o = max(0.0, min(1.0, (2.4 * scale - d_body) / max(1.0, scale)))
                    blend(px, py, 18, 18, 28, cov_o * 245.0)
                if d_body < 0.0:
                    cov_i = max(0.0, min(1.0, -d_body / max(1.0, scale)))
                    tx = max(0.0, min(1.0, abs(px + 0.5 - (cx - 4 * scale)) / (24 * scale)))
                    blend(px, py, 255 - 35 * tx, 225 - 65 * tx, 75 - 55 * tx, cov_i * 255.0)
        # Spodný okraj zvonca
        draw_capsule(cx - 16.5 * scale, cy + 11 * scale, cx + 16.5 * scale, cy + 11 * scale, 4.8 * scale, 18, 18, 28, 245)
        draw_capsule(cx - 16.5 * scale, cy + 11 * scale, cx + 16.5 * scale, cy + 11 * scale, 3.0 * scale, 255, 205, 50, 255)
        # Červená vianočná mašlička navrchu
        draw_capsule(cx, cy - 17 * scale, cx - 8.5 * scale, cy - 22 * scale, 4.2 * scale, 18, 18, 28, 240)
        draw_capsule(cx, cy - 17 * scale, cx + 8.5 * scale, cy - 22 * scale, 4.2 * scale, 18, 18, 28, 240)
        draw_capsule(cx, cy - 17 * scale, cx - 8.5 * scale, cy - 22 * scale, 2.7 * scale, 230, 40, 65, 255)
        draw_capsule(cx, cy - 17 * scale, cx + 8.5 * scale, cy - 22 * scale, 2.7 * scale, 230, 40, 65, 255)
        draw_circle(cx, cy - 17 * scale, 3.0 * scale, 245, 65, 85, 255)

    raw_rows = bytearray()
    for ty in range(size):
        raw_rows.append(0)
        for tx in range(size):
            sr = sg = sb = sa = 0.0
            for sy in range(ty * SS, (ty + 1) * SS):
                for sx in range(tx * SS, (tx + 1) * SS):
                    r, g, b, a = buf[sy][sx]
                    al = a / 255.0
                    sr += r * al
                    sg += g * al
                    sb += b * al
                    sa += al
            avg_a = sa / (SS * SS)
            if avg_a > 0.35:
                R = int(max(0, min(255, round(sr / sa))))
                G = int(max(0, min(255, round(sg / sa))))
                B = int(max(0, min(255, round(sb / sa))))
                if (R, G, B) == (1, 2, 3):
                    B = 4
                raw_rows.extend((R, G, B, 255))
            else:
                raw_rows.extend((0, 0, 0, 0))

    def png_chunk(chunk_type, data):
        c = chunk_type + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(bytes(raw_rows), 6))
        + png_chunk(b"IEND", b"")
    )


SPRITE_SYMBOL_MAP = {
    "❤": ("heart", 0),
    "♥": ("heart", 0),
    "💖": ("heart", 0),
    "💗": ("heart", 1),
    "🩷": ("heart", 1),
    "💛": ("heart", 2),
    "🧡": ("heart", 2),
    "🩵": ("heart", 3),
    "💙": ("heart", 3),
    "💜": ("heart", 4),
    "💚": ("heart", 5),
    "😊": ("smiley", 0),
    "😀": ("smiley", 0),
    "🙂": ("smiley", 0),
    "😉": ("smiley", 1),
    "😍": ("smiley", 2),
    "🥰": ("smiley", 2),
    "😎": ("smiley", 3),
    "🤩": ("smiley", 3),
    "🦋": ("butterfly", -1),  # -1 = automatické striedanie farieb motýľov
    "⭐": ("star", 0),
    "🌟": ("star", 0),
    "✨": ("star", 1),
    "🌸": ("flower", 0),
    "🌺": ("flower", 1),
    "🌼": ("flower", 2),
    "🌻": ("flower", 3),
    "🔥": ("flame", 0),
    "🐾": ("paw", -1),
    "🎄": ("tree", 0),
    "❄": ("snowflake", -1),
    "🎁": ("gift", -1),
    "⛄": ("snowman", 0),
    "☃": ("snowman", 0),
    "🎅": ("santa_hat", 0),
    "🔔": ("bell", 0),
}


def parse_sequence(raw_text, rainbow=False):
    """
    Rozparsuje reťazec na zoznam položiek:
    - ('space', ' ', 0)
    - ('text', ch, 0)
    - ('sprite', kind, variant)
    - ('custom_img', path, 0)
    """
    items = []
    i = 0
    n = len(raw_text)
    sprite_counter = 0

    while i < n:
        # Kontrola vlastného obrázka [IMG:cesta]
        if raw_text.startswith("[IMG:", i):
            end_idx = raw_text.find("]", i + 5)
            if end_idx != -1:
                img_path = raw_text[i + 5 : end_idx].strip()
                items.append(("custom_img", img_path, 0))
                i = end_idx + 1
                continue

        ch = raw_text[i]
        i += 1
        # Ignorujeme neviditeľné Unicode selektory variácií (napr. za ❤)
        if ch in ("\ufe0f", "\ufe0e", "\u200d"):
            continue

        if ch == " ":
            items.append(("space", " ", 0))
        elif ch in SPRITE_SYMBOL_MAP:
            kind, var = SPRITE_SYMBOL_MAP[ch]
            if var == -1 or rainbow:
                var = sprite_counter
            sprite_counter += 1
            items.append(("sprite", kind, var))
        else:
            items.append(("text", ch, 0))

    return items

DEFAULT_CONFIG = {
    "text": "Ahoj! Toto je môj kurzor ✨",
    "mode": "chain_align",       # chain_align | path_snake | fade_trail
    "hide_when_idle": False,     # či sa majú písmenká pri zastavení schovať za kurzor
    "color": "#00E5FF",
    "shadow_color": "#08080C",
    "show_shadow": True,
    "rainbow": False,
    "rainbow_speed": 1.2,
    "font_family": "Segoe UI",
    "font_size": 16,
    "font_bold": True,
    "font_italic": False,
    "spacing": 18,               # rozostup medzi písmenami v px
    "head_offset": 22,           # vzdialenosť prvého písmena od špičky kurzora
    "smoothness": 0.35,          # rýchlosť dobiehania (0.08 = pomalé, 0.8 = okamžité)
    "wave_amplitude": 3.0,       # jemné vlnenie písmen (0 = vypnuté)
    "wave_speed": 4.0,
    "enabled": True,
}


def load_config():
    cfg = DEFAULT_CONFIG.copy()
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
                cfg.update(saved)
        except Exception:
            pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ============================================================================
# Automatická kontrola a inštalácia aktualizácií cez GitHub Releases
# ============================================================================
def parse_version_tuple(version_str):
    """Prevedie reťazec verzie (napr. 'v1.2.0') na porovnateľný tuple celých čísel."""
    cleaned = str(version_str or "").strip().lstrip("vV")
    parts = []
    for seg in cleaned.split("."):
        digits = ""
        for ch in seg:
            if ch.isdigit():
                digits += ch
            else:
                break
        if digits:
            parts.append(int(digits))
        else:
            break
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def fetch_latest_release(timeout=8):
    """Načíta informácie o najnovšom vydaní z GitHub Releases API."""
    req = urllib.request.Request(
        GITHUB_LATEST_API,
        headers={
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    tag = data.get("tag_name", "")
    assets = data.get("assets") or []
    chosen = None
    for a in assets:
        name = a.get("name", "")
        if name.lower() == "text_kurzor_setup.exe":
            chosen = a
            break
        if name.lower().endswith(".exe") and chosen is None:
            chosen = a

    if not chosen:
        return None

    dl_url = chosen.get("browser_download_url", "")
    if not (
        dl_url.startswith("https://github.com/")
        or dl_url.startswith("https://objects.githubusercontent.com/")
        or dl_url.startswith("https://release-assets.githubusercontent.com/")
    ):
        raise ValueError("Neplatná URL adresa aktualizácie.")

    digest = chosen.get("digest") or ""
    expected_sha256 = digest[7:].lower() if digest.lower().startswith("sha256:") else ""

    return {
        "tag": tag,
        "version": tag.lstrip("vV"),
        "url": dl_url,
        "size": int(chosen.get("size") or 0),
        "sha256": expected_sha256,
        "notes": (data.get("body") or "").strip(),
    }


# ============================================================================
# Natívna Windows System Tray ikonka cez ctypes (bez externých knižníc)
# ============================================================================
import threading

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
HOTKEY_SETTINGS_ID = 1
HOTKEY_TOGGLE_ID = 2

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IDI_APPLICATION = 32512
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
CW_USEDEFAULT = -2147483648

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


class SystemTrayIcon:
    """Vytvorí ikonku v System Tray (pri hodinách) s kontextovým menu."""

    def __init__(self, app):
        self.app = app
        self.hwnd = None
        self.nid = None
        self.registered_settings_hk = False
        self.registered_toggle_hk = False
        self._wndproc_ref = WNDPROC(self._wnd_proc)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        class_name = "CursorTextTrayWnd"

        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
        ]
        user32.CreateWindowExW.restype = wintypes.HWND

        self.hwnd = user32.CreateWindowExW(
            0, class_name, "CursorTrayMsgWnd", 0,
            0, 0, 0, 0,
            None, None, hinst, None
        )

        # Načítanie vlastnej ikonky kurzora s písmenkami zo súboru kurzor_ikona.ico
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        hicon = None
        if os.path.exists(ICON_PATH):
            hicon = user32.LoadImageW(None, ICON_PATH, 1, 0, 0, 0x00000010 | 0x00000040)
        if not hicon:
            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
            user32.LoadIconW.restype = wintypes.HICON
            hicon = user32.LoadIconW(None, ctypes.cast(IDI_APPLICATION, wintypes.LPCWSTR))

        self.nid = NOTIFYICONDATAW()
        self.nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        self.nid.hWnd = self.hwnd
        self.nid.uID = 1
        self.nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self.nid.uCallbackMessage = WM_TRAYICON
        self.nid.hIcon = hicon
        self.nid.szTip = "text_kurzor – Animovaný Kurzor (Klikni pre nastavenia)"

        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.nid))

        # Globálne klávesové skratky registrované cez Win32 RegisterHotKey
        # (fungujú spoľahlivo vždy, aj keď je okno skryté alebo je aktívna iná aplikácia)
        self.registered_settings_hk = bool(
            user32.RegisterHotKey(self.hwnd, HOTKEY_SETTINGS_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x4B)
        )
        self.registered_toggle_hk = bool(
            user32.RegisterHotKey(self.hwnd, HOTKEY_TOGGLE_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x4D)
        )

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _show_context_menu(self):
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, 1001, "⚙️ Otvoriť nastavenia")
        toggle_lbl = "⏸ Pozastaviť efekt" if self.app.cfg.get("enabled", True) else "▶ Spustiť efekt"
        user32.AppendMenuW(menu, MF_STRING, 1002, toggle_lbl)
        user32.AppendMenuW(menu, MF_STRING, 1004, "🔄 Skontrolovať aktualizácie")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, 1003, "✖ Ukončiť program")

        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(
            menu,
            TPM_LEFTALIGN | TPM_RETURNCMD | TPM_NONOTIFY,
            pt.x,
            pt.y,
            0,
            self.hwnd,
            None,
        )
        user32.DestroyMenu(menu)

        if cmd == 1001:
            self.app.root.after(0, self.app.show_settings_window)
        elif cmd == 1002:
            self.app.root.after(0, self.app.toggle_enabled)
        elif cmd == 1004:
            self.app.root.after(0, lambda: self.app.check_for_updates(manual=True))
        elif cmd == 1003:
            self.app.root.after(0, self.app.quit_app)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_HOTKEY:
            if wparam == HOTKEY_SETTINGS_ID:
                self.app.root.after(0, self.app.show_settings_window)
            elif wparam == HOTKEY_TOGGLE_ID:
                self.app.root.after(0, self.app.toggle_enabled)
            return 0
        elif msg == WM_TRAYICON:
            if lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self.app.root.after(0, self.app.show_settings_window)
            elif lparam == WM_RBUTTONUP:
                self._show_context_menu()
            return 0
        elif msg == WM_DESTROY:
            self.remove()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def remove(self):
        if self.hwnd:
            for hk_id in (HOTKEY_SETTINGS_ID, HOTKEY_TOGGLE_ID):
                try:
                    user32.UnregisterHotKey(self.hwnd, hk_id)
                except Exception:
                    pass
            self.registered_settings_hk = False
            self.registered_toggle_hk = False
        if self.nid:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
            except Exception:
                pass
            self.nid = None


# ============================================================================
# Hlavná aplikácia: Priehľadný Overlay + Fyzika Hadíka + Okno Nastavení
# ============================================================================
class CursorTextApp:
    TRANSPARENT_KEY = "#010203"  # Špeciálna farba pre priehľadnosť okna

    def __init__(self):
        ensure_icon_files()
        self.cfg = load_config()
        self.running = True

        # Hlavné okno = priehľadný click-through overlay cez celú obrazovku
        self.root = tk.Tk()
        self.root.title("Kurzor Text Overlay")
        if os.path.exists(ICON_PATH):
            try:
                self.root.iconbitmap(default=ICON_PATH)
            except Exception:
                pass
        self.vx, self.vy, self.vw, self.vh = get_virtual_screen_rect()
        self.root.geometry(f"{self.vw}x{self.vh}+{self.vx}+{self.vy}")
        self.root.overrideredirect(True)
        self.root.config(bg=self.TRANSPARENT_KEY)
        self.root.attributes("-transparentcolor", self.TRANSPARENT_KEY)
        self.root.attributes("-topmost", True)

        self.canvas = tk.Canvas(
            self.root,
            width=self.vw,
            height=self.vh,
            bg=self.TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        # Stav fyziky a stopy
        mx, my = get_cursor_pos()
        self.last_mx = mx - self.vx
        self.last_my = my - self.vy
        self.last_move_time = time.perf_counter()
        self.move_blend = 0.0        # 0.0 = stojí, 1.0 = v pohybe
        self.visible_ratio = 1.0     # pre postupné vynáranie pri pohybe
        self.topmost_timer = 0

        # História dráhy pre režim "path_snake"
        self.path_history = [(self.last_mx, self.last_my)]
        self.max_path_length = 2500.0

        # Častice pre režim "fade_trail"
        self.spawned_particles = []
        self.spawn_dist_accum = 0.0
        self.spawn_char_index = 0

        # Cache pre vygenerované farebné obrázky (PhotoImage) a položky hadíka
        self.sprite_cache = {}
        self.custom_img_cache = {}
        self.ui_icons = {}
        self.parsed_items = []
        self.nodes = []
        self.rebuild_nodes()

        # Nastavenie Win32 click-through štýlu po vykreslení okna
        self.root.update_idletasks()
        self.overlay_hwnd = user32.GetParent(self.root.winfo_id())
        if not self.overlay_hwnd:
            self.overlay_hwnd = self.root.winfo_id()
        self._make_click_through(self.overlay_hwnd)

        # Vytvorenie ovládacieho okna (Settings UI) a System Tray ikonky
        self._build_settings_window()
        if any(arg in ("--minimized", "--tray", "/minimized") for arg in sys.argv[1:]):
            self.hide_settings_window()
        self.tray = SystemTrayIcon(self)

        # Klávesové skratky: Ctrl+Alt+K (nastavenia) a Ctrl+Alt+M (zapnúť/vypnúť efekt)
        self.hotkey_was_down = False
        self.toggle_hotkey_was_down = False
        self.update_in_progress = False

        # Tichá kontrola aktualizácií krátko po štarte
        self.root.after(4000, lambda: self.check_for_updates(manual=False))

        # Spustenie hlavnej 60 FPS animačnej slučky
        self.animate()

    def _make_click_through(self, hwnd):
        """Nastaví okno tak, aby prepúšťalo všetky kliknutia myšou (click-through) a nebolo v Alt+Tab."""
        ex_style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        new_style = (
            ex_style
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_TOPMOST
            | WS_EX_TOOLWINDOW
            | WS_EX_NOACTIVATE
        )
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )

    def _get_font_tuple(self, size_override=None):
        size = size_override if size_override is not None else int(self.cfg["font_size"])
        styles = []
        if self.cfg.get("font_bold"):
            styles.append("bold")
        if self.cfg.get("font_italic"):
            styles.append("italic")
        style_str = " ".join(styles) if styles else "normal"
        return (self.cfg["font_family"], size, style_str)

    def _get_sprite_size(self, font_size_override=None):
        fs = font_size_override if font_size_override is not None else int(self.cfg.get("font_size", 16))
        return max(16, min(68, int(round(fs * 1.75 / 4.0) * 4)))

    def get_sprite_photo(self, kind, variant, size, frame=0):
        key = (kind, int(variant), int(size), int(frame))
        if key not in self.sprite_cache:
            png_data = render_sprite_rgba(kind, int(variant), int(size), int(frame))
            self.sprite_cache[key] = tk.PhotoImage(data=png_data)
        return self.sprite_cache[key]

    def get_custom_photo(self, path, size):
        key = (path, int(size))
        if key not in self.custom_img_cache:
            try:
                base_img = tk.PhotoImage(file=path)
                w = max(1, base_img.width())
                if w > size * 1.5:
                    factor = max(1, int(round(w / size)))
                    base_img = base_img.subsample(factor, factor)
                elif w * 1.5 < size:
                    factor = max(1, int(round(size / w)))
                    base_img = base_img.zoom(factor, factor)
                self.custom_img_cache[key] = base_img
            except Exception:
                # Ak sa súbor nepodarí načítať, vrátime hviezdičku
                return self.get_sprite_photo("star", 0, size, 0)
        return self.custom_img_cache[key]

    def rebuild_nodes(self):
        """Prebuduje canvas objekty pre písmenká textu aj farebné obrázky."""
        self.canvas.delete("all")
        self.nodes.clear()
        self.spawned_particles.clear()

        text = self.cfg.get("text", "")
        self.parsed_items = parse_sequence(text, self.cfg.get("rainbow", False))
        if not self.parsed_items:
            return

        mx, my = get_cursor_pos()
        cx, cy = mx - self.vx, my - self.vy
        font_tuple = self._get_font_tuple()
        sprite_sz = self._get_sprite_size()
        spacing = float(self.cfg.get("spacing", 18))
        head_offset = float(self.cfg.get("head_offset", 22))

        for i, (item_type, val, variant) in enumerate(self.parsed_items):
            start_x = cx + head_offset + i * spacing
            start_y = cy
            if item_type == "space":
                self.nodes.append({
                    "item_type": "space",
                    "val": val,
                    "variant": 0,
                    "x": start_x,
                    "y": start_y,
                    "shadow_id": None,
                    "text_id": None,
                    "index": i,
                })
                continue

            if item_type == "sprite":
                photo = self.get_sprite_photo(val, variant, sprite_sz, frame=0)
                img_id = self.canvas.create_image(start_x, start_y, image=photo)
                self.nodes.append({
                    "item_type": "sprite",
                    "val": val,
                    "variant": variant,
                    "sprite_size": sprite_sz,
                    "x": start_x,
                    "y": start_y,
                    "shadow_id": None,
                    "text_id": img_id,
                    "index": i,
                })
            elif item_type == "custom_img":
                photo = self.get_custom_photo(val, sprite_sz)
                img_id = self.canvas.create_image(start_x, start_y, image=photo)
                self.nodes.append({
                    "item_type": "custom_img",
                    "val": val,
                    "variant": 0,
                    "sprite_size": sprite_sz,
                    "x": start_x,
                    "y": start_y,
                    "shadow_id": None,
                    "text_id": img_id,
                    "index": i,
                })
            else:
                shadow_id = self.canvas.create_text(
                    start_x + 1.5,
                    start_y + 1.5,
                    text=val,
                    font=font_tuple,
                    fill=self.cfg.get("shadow_color", "#08080C"),
                    state="normal" if self.cfg.get("show_shadow", True) else "hidden",
                )
                text_id = self.canvas.create_text(
                    start_x,
                    start_y,
                    text=val,
                    font=font_tuple,
                    fill=self.cfg.get("color", "#00E5FF"),
                )
                self.nodes.append({
                    "item_type": "text",
                    "val": val,
                    "variant": 0,
                    "x": start_x,
                    "y": start_y,
                    "shadow_id": shadow_id,
                    "text_id": text_id,
                    "index": i,
                })

    # ========================================================================
    # Fyzika a vykresľovanie (60 FPS)
    # ========================================================================
    def _record_path_point(self, cx, cy):
        if not self.path_history:
            self.path_history.append((cx, cy))
            return
        lx, ly = self.path_history[0]
        dist = math.hypot(cx - lx, cy - ly)
        if dist >= 1.5:
            self.path_history.insert(0, (cx, cy))
            # Orežeme históriu na max_path_length
            total = 0.0
            cutoff = len(self.path_history)
            for idx in range(len(self.path_history) - 1):
                x1, y1 = self.path_history[idx]
                x2, y2 = self.path_history[idx + 1]
                total += math.hypot(x2 - x1, y2 - y1)
                if total > self.max_path_length:
                    cutoff = idx + 2
                    break
            if cutoff < len(self.path_history):
                del self.path_history[cutoff:]

    def _sample_path(self, target_dist):
        """Vráti bod (x, y) na histórii dráhy vo vzdialenosti target_dist od kurzora."""
        if not self.path_history:
            return self.last_mx, self.last_my
        if len(self.path_history) == 1 or target_dist <= 0:
            return self.path_history[0]

        accum = 0.0
        for i in range(len(self.path_history) - 1):
            x1, y1 = self.path_history[i]
            x2, y2 = self.path_history[i + 1]
            seg = math.hypot(x2 - x1, y2 - y1)
            if accum + seg >= target_dist and seg > 1e-5:
                t = (target_dist - accum) / seg
                return x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            accum += seg

        return self.path_history[-1]

    def animate(self):
        if not self.running:
            return

        now = time.perf_counter()

        # Záložná kontrola skratiek cez GetAsyncKeyState len ak RegisterHotKey zlyhal
        tray = getattr(self, "tray", None)
        ctrl_down = (user32.GetAsyncKeyState(0x11) & 0x8000) != 0
        alt_down = (user32.GetAsyncKeyState(0x12) & 0x8000) != 0

        if not (tray and tray.registered_settings_hk):
            k_down = (user32.GetAsyncKeyState(0x4B) & 0x8000) != 0
            if ctrl_down and alt_down and k_down:
                if not self.hotkey_was_down:
                    self.hotkey_was_down = True
                    self.show_settings_window()
            else:
                self.hotkey_was_down = False

        if not (tray and tray.registered_toggle_hk):
            m_down = (user32.GetAsyncKeyState(0x4D) & 0x8000) != 0
            if ctrl_down and alt_down and m_down:
                if not self.toggle_hotkey_was_down:
                    self.toggle_hotkey_was_down = True
                    self.toggle_enabled()
            else:
                self.toggle_hotkey_was_down = False

        # Pravidelné udržanie Topmost vrstvy
        self.topmost_timer += 1
        if self.topmost_timer >= 120:
            self.topmost_timer = 0
            user32.SetWindowPos(
                self.overlay_hwnd,
                HWND_TOPMOST,
                0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )

        if not self.cfg.get("enabled", True):
            self.canvas.itemconfig("all", state="hidden")
            self.root.after(20, self.animate)
            return

        mx, my = get_cursor_pos()
        cx = mx - self.vx
        cy = my - self.vy

        move_dist = math.hypot(cx - self.last_mx, cy - self.last_my)
        if move_dist > 0.5:
            self.last_move_time = now
            self._record_path_point(cx, cy)

        idle_seconds = now - self.last_move_time
        if idle_seconds < 0.18:
            self.move_blend = min(1.0, self.move_blend + 0.18)
        else:
            self.move_blend = max(0.0, self.move_blend - 0.06)

        # Postupné vynáranie/skrývanie ak je zapnuté "hide_when_idle"
        if self.cfg.get("hide_when_idle", False):
            if idle_seconds < 0.25:
                self.visible_ratio = min(1.0, self.visible_ratio + 0.08)
            else:
                self.visible_ratio = max(0.0, self.visible_ratio - 0.04)
        else:
            self.visible_ratio = 1.0

        mode = self.cfg.get("mode", "chain_align")
        if mode == "fade_trail":
            self._update_fade_trail(cx, cy, move_dist, now)
        else:
            self._update_snake(cx, cy, now, mode)

        self.last_mx = cx
        self.last_my = cy

        self.root.after(16, self.animate)  # ~60 FPS

    def _update_snake(self, cx, cy, now, mode):
        if not self.nodes:
            return

        spacing = float(self.cfg.get("spacing", 18))
        head_offset = float(self.cfg.get("head_offset", 22))
        smooth = float(self.cfg.get("smoothness", 0.35))
        wave_amp = float(self.cfg.get("wave_amplitude", 3.0))
        wave_spd = float(self.cfg.get("wave_speed", 4.0))
        show_shadow = self.cfg.get("show_shadow", True)
        rainbow = self.cfg.get("rainbow", False)
        rainbow_spd = float(self.cfg.get("rainbow_speed", 1.2))
        base_color = self.cfg.get("color", "#00E5FF")

        n_total = len(self.nodes)
        visible_count = int(math.ceil(self.visible_ratio * n_total))

        for i, node in enumerate(self.nodes):
            if mode == "path_snake":
                # Písmenká presne kopírujú zaznamenanú krivku pohybu kurzora
                dist_on_path = (head_offset + i * spacing) * self.visible_ratio
                tx, ty = self._sample_path(dist_on_path)
                node["x"] += (tx - node["x"]) * min(1.0, smooth * 1.4)
                node["y"] += (ty - node["y"]) * min(1.0, smooth * 1.4)
            else:
                # Režim "chain_align": pružná reťaz pri pohybe + čitateľné zarovnanie pri zastavení
                if i == 0:
                    # Prvé písmenko sleduje kurzor s odstupom
                    if self.move_blend > 0.3 and len(self.path_history) >= 2:
                        tx, ty = self._sample_path(head_offset * self.visible_ratio)
                    else:
                        tx = cx + head_offset * self.visible_ratio
                        ty = cy + 4.0 * self.visible_ratio
                    node["x"] += (tx - node["x"]) * min(1.0, smooth * 1.3)
                    node["y"] += (ty - node["y"]) * min(1.0, smooth * 1.3)
                else:
                    prev = self.nodes[i - 1]
                    dx = node["x"] - prev["x"]
                    dy = node["y"] - prev["y"]
                    dist = math.hypot(dx, dy)
                    eff_spacing = spacing * self.visible_ratio

                    # Pozícia na reťazi (ťahá sa ako článok reťaze za predchádzajúcim písmenkom)
                    if dist > 0.01:
                        chain_x = prev["x"] + (dx / dist) * eff_spacing
                        chain_y = prev["y"] + (dy / dist) * eff_spacing
                    else:
                        chain_x = prev["x"] + eff_spacing
                        chain_y = prev["y"]

                    # Pozícia v čitateľnom riadku (keď myš zastaví)
                    line_x = prev["x"] + eff_spacing
                    line_y = prev["y"]

                    # Plynulý prechod medzi hadíkom v pohybe a zarovnaným textom v pokoji
                    b = self.move_blend
                    tx = chain_x * b + line_x * (1.0 - b)
                    ty = chain_y * b + line_y * (1.0 - b)

                    node["x"] += (tx - node["x"]) * smooth
                    node["y"] += (ty - node["y"]) * smooth

            # Vykreslenie na Canvas
            if node["text_id"] is None:
                continue

            if i >= visible_count or self.visible_ratio <= 0.02:
                self.canvas.itemconfig(node["text_id"], state="hidden")
                if node["shadow_id"]:
                    self.canvas.itemconfig(node["shadow_id"], state="hidden")
                continue

            # Jemné vlnenie (wave efekt)
            wave_y = 0.0
            if wave_amp > 0.05:
                wave_y = math.sin(now * wave_spd - i * 0.55) * wave_amp * self.visible_ratio

            draw_x = node["x"]
            draw_y = node["y"] + wave_y

            item_type = node.get("item_type", "text")
            if item_type == "sprite":
                kind = node["val"]
                variant = node["variant"]
                sp_size = node.get("sprite_size", 28)
                # Animácia pre motýle (mávanie krídel), plamienky a srdiečka
                if kind == "butterfly":
                    frame = int(now * 9.0 + i) % 4
                elif kind == "flame":
                    frame = int(now * 10.0 + i) % 3
                elif kind == "heart":
                    frame = int(now * 5.0 + i) % 4
                elif kind == "tree":
                    frame = int(now * 3.0 + i) % 2
                else:
                    frame = 0
                if rainbow:
                    variant = int(now * rainbow_spd * 2.0 + i) % 6
                photo = self.get_sprite_photo(kind, variant, sp_size, frame)
                self.canvas.coords(node["text_id"], draw_x, draw_y)
                self.canvas.itemconfig(node["text_id"], image=photo, state="normal")
            elif item_type == "custom_img":
                self.canvas.coords(node["text_id"], draw_x, draw_y)
                self.canvas.itemconfig(node["text_id"], state="normal")
            else:
                # Farba (dúhový prechod alebo pevná farba)
                if rainbow:
                    hue = (now * rainbow_spd * 0.25 - i * 0.045) % 1.0
                    color = hsv_to_hex(hue, 0.85, 1.0)
                else:
                    color = base_color

                self.canvas.coords(node["text_id"], draw_x, draw_y)
                self.canvas.itemconfig(node["text_id"], fill=color, state="normal")

                if node["shadow_id"]:
                    if show_shadow:
                        self.canvas.coords(node["shadow_id"], draw_x + 1.5, draw_y + 1.5)
                        self.canvas.itemconfig(node["shadow_id"], state="normal")
                    else:
                        self.canvas.itemconfig(node["shadow_id"], state="hidden")

    def _update_fade_trail(self, cx, cy, move_dist, now):
        """Režim miznúcej stopy: pri pohybe sa rodia písmenká alebo obrázky na mieste kurzora a postupne miznú."""
        # Skryjeme trvalé uzly hadíka
        for node in self.nodes:
            if node["text_id"]:
                self.canvas.itemconfig(node["text_id"], state="hidden")
            if node["shadow_id"]:
                self.canvas.itemconfig(node["shadow_id"], state="hidden")

        if not self.parsed_items:
            return

        spacing = max(8.0, float(self.cfg.get("spacing", 18)))
        self.spawn_dist_accum += move_dist

        if self.spawn_dist_accum >= spacing:
            self.spawn_dist_accum = 0.0
            item_type, val, variant = self.parsed_items[self.spawn_char_index % len(self.parsed_items)]
            self.spawn_char_index = (self.spawn_char_index + 1) % len(self.parsed_items)

            if item_type != "space":
                head_offset = float(self.cfg.get("head_offset", 22)) * 0.5
                px = cx + head_offset
                py = cy + head_offset

                if item_type == "sprite":
                    sp_size = self._get_sprite_size()
                    if self.cfg.get("rainbow", False):
                        variant = int(now * 3.0 + self.spawn_char_index) % 6
                    photo = self.get_sprite_photo(val, variant, sp_size, 0)
                    img_id = self.canvas.create_image(px, py, image=photo)
                    self.spawned_particles.append({
                        "born": now,
                        "x": px,
                        "y": py,
                        "txt_id": img_id,
                        "sh_id": None,
                        "item_type": "sprite",
                        "val": val,
                        "variant": variant,
                    })
                elif item_type == "custom_img":
                    sp_size = self._get_sprite_size()
                    photo = self.get_custom_photo(val, sp_size)
                    img_id = self.canvas.create_image(px, py, image=photo)
                    self.spawned_particles.append({
                        "born": now,
                        "x": px,
                        "y": py,
                        "txt_id": img_id,
                        "sh_id": None,
                        "item_type": "custom_img",
                        "val": val,
                        "variant": 0,
                    })
                else:
                    if self.cfg.get("rainbow", False):
                        hue = (now * float(self.cfg.get("rainbow_speed", 1.2)) * 0.3) % 1.0
                        color = hsv_to_hex(hue, 0.85, 1.0)
                    else:
                        color = self.cfg.get("color", "#00E5FF")

                    font_tuple = self._get_font_tuple()
                    sh_id = None
                    if self.cfg.get("show_shadow", True):
                        sh_id = self.canvas.create_text(
                            px + 1.5, py + 1.5,
                            text=val,
                            font=font_tuple,
                            fill=self.cfg.get("shadow_color", "#08080C"),
                        )
                    txt_id = self.canvas.create_text(
                        px, py,
                        text=val,
                        font=font_tuple,
                        fill=color,
                    )
                    self.spawned_particles.append({
                        "born": now,
                        "x": px,
                        "y": py,
                        "txt_id": txt_id,
                        "sh_id": sh_id,
                        "item_type": "text",
                        "val": val,
                        "variant": 0,
                    })

        # Aktualizácia a zmenšovanie/miznutie narodených písmeniek alebo obrázkov
        lifetime = 0.95
        base_size = int(self.cfg.get("font_size", 16))
        alive = []
        for p in self.spawned_particles:
            age = now - p["born"]
            if age >= lifetime:
                self.canvas.delete(p["txt_id"])
                if p["sh_id"]:
                    self.canvas.delete(p["sh_id"])
                continue

            progress = age / lifetime
            p["y"] -= 0.45  # jemné stúpanie nahor
            scale_size = max(6, int(base_size * (1.0 - progress * 0.55)))

            if p.get("item_type") == "sprite":
                sp_sz = self._get_sprite_size(font_size_override=scale_size)
                photo = self.get_sprite_photo(p["val"], p["variant"], sp_sz, 0)
                self.canvas.coords(p["txt_id"], p["x"], p["y"])
                self.canvas.itemconfig(p["txt_id"], image=photo)
            elif p.get("item_type") == "custom_img":
                self.canvas.coords(p["txt_id"], p["x"], p["y"])
            else:
                f_tuple = self._get_font_tuple(size_override=scale_size)
                self.canvas.coords(p["txt_id"], p["x"], p["y"])
                self.canvas.itemconfig(p["txt_id"], font=f_tuple)
                if p["sh_id"]:
                    self.canvas.coords(p["sh_id"], p["x"] + 1.5, p["y"] + 1.5)
                    self.canvas.itemconfig(p["sh_id"], font=f_tuple)

            alive.append(p)
        self.spawned_particles = alive

    # ========================================================================
    # Ovládací panel (Okno nastavení + System Tray)
    # ========================================================================
    def _build_settings_window(self):
        self.win = tk.Toplevel(self.root)
        self.win.title("text_kurzor – Nastavenia")
        self.win.resizable(False, False)
        self.win.configure(bg="#181824")
        if os.path.exists(ICON_PATH):
            try:
                self.win.iconbitmap(ICON_PATH)
            except Exception:
                pass

        # Pri kliknutí na X okno len schováme, alebo ponúkneme minimalizáciu
        self.win.protocol("WM_DELETE_WINDOW", self.hide_settings_window)

        style = ttk.Style(self.win)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        bg_dark = "#181824"
        card_bg = "#232336"
        fg_main = "#F2F4F8"
        fg_muted = "#A0A6B8"
        accent = "#00E5FF"

        main_frame = tk.Frame(self.win, bg=bg_dark, padx=16, pady=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Hlavička s novou ikonkou
        header_row = tk.Frame(main_frame, bg=bg_dark)
        header_row.pack(fill=tk.X, pady=(0, 6))

        self._header_icon_img = None
        if os.path.exists(PNG_ICON_PATH):
            try:
                self._header_icon_img = tk.PhotoImage(file=PNG_ICON_PATH)
                tk.Label(header_row, image=self._header_icon_img, bg=bg_dark).pack(
                    side=tk.LEFT, padx=(0, 10)
                )
            except Exception:
                pass

        title_col = tk.Frame(header_row, bg=bg_dark)
        title_col.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Label(
            title_col,
            text="Animovaný Kurzor – Text a Obrázky",
            font=("Segoe UI", 14, "bold"),
            bg=bg_dark,
            fg=fg_main,
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="Zapnúť/Vypnúť: Ctrl+Alt+M  |  Nastavenia: Ctrl+Alt+K",
            font=("Segoe UI", 9, "bold"),
            bg=bg_dark,
            fg=fg_muted,
        ).pack(anchor="w")

        update_col = tk.Frame(header_row, bg=bg_dark)
        update_col.pack(side=tk.RIGHT, padx=(8, 0))
        tk.Label(
            update_col,
            text=f"Verzia v{APP_VERSION}",
            font=("Segoe UI", 8, "bold"),
            bg=bg_dark,
            fg=fg_muted,
        ).pack(anchor="e")
        self.update_btn = tk.Button(
            update_col,
            text="🔄 Aktualizovať",
            command=lambda: self.check_for_updates(manual=True),
            bg="#1F3A4D",
            fg=accent,
            activebackground="#2E3250",
            activeforeground=accent,
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=3,
        )
        self.update_btn.pack(anchor="e", pady=(2, 0))

        # 1. Sekcia: Text alebo Reťazec obrázkov
        sec_text = tk.LabelFrame(
            main_frame,
            text=" 🖼️ Text alebo Reťazec obrázkov za kurzorom ",
            font=("Segoe UI", 10, "bold"),
            bg=card_bg,
            fg=accent,
            bd=1,
            padx=10,
            pady=8,
        )
        sec_text.pack(fill=tk.X, pady=4)

        entry_row = tk.Frame(sec_text, bg=card_bg)
        entry_row.pack(fill=tk.X)

        self.text_var = tk.StringVar(value=self.cfg["text"])
        self.text_var.trace_add("write", self._on_text_change)
        entry = tk.Entry(
            entry_row,
            textvariable=self.text_var,
            font=("Segoe UI", 11),
            bg="#12121C",
            fg="#FFFFFF",
            insertbackground="#FFFFFF",
            relief=tk.FLAT,
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)

        tk.Button(
            entry_row,
            text="🗑 Vymazať",
            command=lambda: self.text_var.set(""),
            bg="#373752",
            fg="#FFD166",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=8,
            pady=4,
        ).pack(side=tk.RIGHT, padx=(6, 0))

        # Predpripravené reťazce obrázkov (Srdiečka, Smajlíky, Motýle, Hviezdičky...)
        tk.Label(
            sec_text,
            text="Rýchla voľba hotového reťazca obrázkov (klikni pre zmenu):",
            font=("Segoe UI", 8, "bold"),
            bg=card_bg,
            fg=fg_muted,
        ).pack(anchor="w", pady=(6, 3))

        # Pripravíme si mini-ikonky pre tlačidlá
        icon_keys = [
            "heart", "smiley", "butterfly", "star", "flower", "flame", "paw",
            "tree", "snowflake", "gift", "snowman", "santa_hat", "bell",
        ]
        for k in icon_keys:
            self.ui_icons[k] = self.get_sprite_photo(k, 0, 20, 0)

        preset_rows = [
            [
                (" Srdiečka", "heart", "❤🩷💛🩵💜💚❤🩷"),
                (" Smajlíky", "smiley", "😊😉😍😎😊😉😍😎"),
                (" Motýle", "butterfly", "🦋🦋🦋🦋🦋🦋🦋"),
                (" Hviezdičky", "star", "⭐✨⭐✨⭐✨⭐✨"),
            ],
            [
                (" Kvietky", "flower", "🌸🌺🌼🌻🌸🌺🌼"),
                (" Plamienky", "flame", "🔥🔥🔥🔥🔥🔥🔥🔥"),
                (" Labky", "paw", "🐾🐾🐾🐾🐾🐾🐾"),
                (" Mix", "heart", "❤🦋⭐😊🌸🔥🐾"),
            ],
            [
                (" Vianoce", "tree", "🎄❄🎁⛄🎅🔔🎄❄"),
                (" Stromčeky", "tree", "🎄🎄🎄🎄🎄🎄🎄"),
                (" Vločky", "snowflake", "❄❄❄❄❄❄❄"),
                (" Darčeky", "gift", "🎁🎁🎁🎁🎁🎁🎁"),
            ],
        ]
        for row_items in preset_rows:
            row_frame = tk.Frame(sec_text, bg=card_bg)
            row_frame.pack(fill=tk.X, pady=2)
            for lbl, icon_k, seq in row_items:
                tk.Button(
                    row_frame,
                    text=lbl,
                    image=self.ui_icons[icon_k],
                    compound=tk.LEFT,
                    command=lambda s=seq: self._apply_image_preset(s),
                    bg="#161625",
                    fg=fg_main,
                    activebackground="#2E3250",
                    activeforeground=accent,
                    font=("Segoe UI", 9, "bold"),
                    relief=tk.FLAT,
                    padx=6,
                    pady=3,
                ).pack(side=tk.LEFT, padx=(0, 5), expand=True, fill=tk.X)

        # Riadok na pridanie 1 obrázka do vlastnej kombinácie alebo vlastného PNG súboru
        add_row = tk.Frame(sec_text, bg=card_bg)
        add_row.pack(fill=tk.X, pady=(5, 0))

        tk.Label(
            add_row,
            text="Pridať po jednom:",
            font=("Segoe UI", 8),
            bg=card_bg,
            fg=fg_muted,
        ).pack(side=tk.LEFT, padx=(0, 4))

        single_items = [
            ("heart", "❤"),
            ("smiley", "😊"),
            ("butterfly", "🦋"),
            ("star", "⭐"),
            ("flower", "🌸"),
            ("flame", "🔥"),
            ("paw", "🐾"),
        ]
        for icon_k, sym in single_items:
            tk.Button(
                add_row,
                image=self.ui_icons[icon_k],
                command=lambda s=sym: self._append_symbol(s),
                bg="#161625",
                activebackground="#2E3250",
                relief=tk.FLAT,
                padx=3,
                pady=2,
            ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            add_row,
            text="📁 Vlastný PNG...",
            command=self._pick_custom_image,
            bg="#283593",
            fg="#FFFFFF",
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=6,
            pady=3,
        ).pack(side=tk.RIGHT)

        tk.Button(
            add_row,
            text="🔤 Text",
            command=lambda: self.text_var.set("Ahoj! Toto je môj kurzor ✨"),
            bg="#1F3A4D",
            fg=accent,
            font=("Segoe UI", 8, "bold"),
            relief=tk.FLAT,
            padx=6,
            pady=3,
        ).pack(side=tk.RIGHT, padx=4)

        # Riadok vianočných symbolov na pridanie po jednom
        xmas_row = tk.Frame(sec_text, bg=card_bg)
        xmas_row.pack(fill=tk.X, pady=(4, 0))

        tk.Label(
            xmas_row,
            text="Vianočné symboly:",
            font=("Segoe UI", 8),
            bg=card_bg,
            fg=fg_muted,
        ).pack(side=tk.LEFT, padx=(0, 4))

        xmas_items = [
            ("tree", "🎄"),
            ("snowflake", "❄"),
            ("gift", "🎁"),
            ("snowman", "⛄"),
            ("santa_hat", "🎅"),
            ("bell", "🔔"),
        ]
        for icon_k, sym in xmas_items:
            tk.Button(
                xmas_row,
                image=self.ui_icons[icon_k],
                command=lambda s=sym: self._append_symbol(s),
                bg="#161625",
                activebackground="#2E3250",
                relief=tk.FLAT,
                padx=3,
                pady=2,
            ).pack(side=tk.LEFT, padx=2)

        # 2. Sekcia: Štýl a správanie
        sec_mode = tk.LabelFrame(
            main_frame,
            text=" 🐍 Štýl pohybu ",
            font=("Segoe UI", 10, "bold"),
            bg=card_bg,
            fg=accent,
            bd=1,
            padx=12,
            pady=8,
        )
        sec_mode.pack(fill=tk.X, pady=5)

        self.mode_var = tk.StringVar(value=self.cfg["mode"])
        modes = [
            ("Hadík – pružná reťaz (pri zastavení sa zarovná do slova)", "chain_align"),
            ("Hadík – presne kopíruje krivku dráhy kurzora", "path_snake"),
            ("Miznúca stopa – písmenká sa vynárajú na mieste a miznú", "fade_trail"),
        ]
        for label_txt, val in modes:
            tk.Radiobutton(
                sec_mode,
                text=label_txt,
                variable=self.mode_var,
                value=val,
                command=self._on_settings_change,
                bg=card_bg,
                fg=fg_main,
                selectcolor="#12121C",
                activebackground=card_bg,
                activeforeground=accent,
                font=("Segoe UI", 9),
            ).pack(anchor="w", pady=1)

        self.hide_idle_var = tk.BooleanVar(value=self.cfg.get("hide_when_idle", False))
        tk.Checkbutton(
            sec_mode,
            text="Vynoriť písmenká iba pri pohybe (pri zastavení sa stiahnu za kurzor)",
            variable=self.hide_idle_var,
            command=self._on_settings_change,
            bg=card_bg,
            fg="#FFD166",
            selectcolor="#12121C",
            activebackground=card_bg,
            activeforeground="#FFD166",
            font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(4, 0))

        # 3. Sekcia: Vzhľad a Farby
        sec_look = tk.LabelFrame(
            main_frame,
            text=" 🎨 Farba a Písmo ",
            font=("Segoe UI", 10, "bold"),
            bg=card_bg,
            fg=accent,
            bd=1,
            padx=12,
            pady=8,
        )
        sec_look.pack(fill=tk.X, pady=5)

        row_color = tk.Frame(sec_look, bg=card_bg)
        row_color.pack(fill=tk.X, pady=2)

        self.color_btn = tk.Button(
            row_color,
            text="Vybrať farbu",
            command=self._pick_color,
            bg=self.cfg["color"],
            fg="#000000",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
        )
        self.color_btn.pack(side=tk.LEFT, padx=(0, 12))

        self.rainbow_var = tk.BooleanVar(value=self.cfg.get("rainbow", False))
        tk.Checkbutton(
            row_color,
            text="🌈 Dúhový efekt (Rainbow)",
            variable=self.rainbow_var,
            command=self._on_settings_change,
            bg=card_bg,
            fg=fg_main,
            selectcolor="#12121C",
            activebackground=card_bg,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=4)

        self.shadow_var = tk.BooleanVar(value=self.cfg.get("show_shadow", True))
        tk.Checkbutton(
            row_color,
            text="Tieň písma",
            variable=self.shadow_var,
            command=self._on_settings_change,
            bg=card_bg,
            fg=fg_main,
            selectcolor="#12121C",
            activebackground=card_bg,
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT, padx=6)

        row_font = tk.Frame(sec_look, bg=card_bg)
        row_font.pack(fill=tk.X, pady=(8, 2))

        tk.Label(row_font, text="Písmo:", bg=card_bg, fg=fg_main, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.font_var = tk.StringVar(value=self.cfg.get("font_family", "Segoe UI"))
        font_choices = ["Segoe UI", "Consolas", "Arial", "Comic Sans MS", "Georgia", "Impact", "Verdana"]
        font_menu = ttk.Combobox(
            row_font,
            textvariable=self.font_var,
            values=font_choices,
            width=15,
            state="readonly",
        )
        font_menu.pack(side=tk.LEFT, padx=6)
        font_menu.bind("<<ComboboxSelected>>", lambda e: self._on_text_change())

        self.bold_var = tk.BooleanVar(value=self.cfg.get("font_bold", True))
        tk.Checkbutton(
            row_font,
            text="Tučné",
            variable=self.bold_var,
            command=self._on_text_change,
            bg=card_bg,
            fg=fg_main,
            selectcolor="#12121C",
            activebackground=card_bg,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=4)

        self.italic_var = tk.BooleanVar(value=self.cfg.get("font_italic", False))
        tk.Checkbutton(
            row_font,
            text="Kurzíva",
            variable=self.italic_var,
            command=self._on_text_change,
            bg=card_bg,
            fg=fg_main,
            selectcolor="#12121C",
            activebackground=card_bg,
            font=("Segoe UI", 9, "italic"),
        ).pack(side=tk.LEFT, padx=4)

        # 4. Sekcia: Posuvníky (Veľkosť, Rozostup, Rýchlosť, Vlnenie)
        sec_sliders = tk.LabelFrame(
            main_frame,
            text=" ⚙️ Veľkosť a Dynamika ",
            font=("Segoe UI", 10, "bold"),
            bg=card_bg,
            fg=accent,
            bd=1,
            padx=12,
            pady=8,
        )
        sec_sliders.pack(fill=tk.X, pady=5)

        self.size_var = tk.IntVar(value=int(self.cfg.get("font_size", 16)))
        self._add_slider(sec_sliders, "Veľkosť písma:", self.size_var, 10, 42, self._on_text_change)

        self.spacing_var = tk.IntVar(value=int(self.cfg.get("spacing", 18)))
        self._add_slider(sec_sliders, "Rozostup písmen:", self.spacing_var, 8, 45, self._on_settings_change)

        self.speed_var = tk.IntVar(value=int(float(self.cfg.get("smoothness", 0.35)) * 100))
        self._add_slider(sec_sliders, "Pružnosť / Rýchlosť:", self.speed_var, 8, 85, self._on_settings_change)

        self.wave_var = tk.IntVar(value=int(float(self.cfg.get("wave_amplitude", 3.0))))
        self._add_slider(sec_sliders, "Vlnenie písmen:", self.wave_var, 0, 15, self._on_settings_change)

        # 5. Spodné tlačidlá
        btn_frame = tk.Frame(main_frame, bg=bg_dark, pady=8)
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM)

        self.toggle_btn = tk.Button(
            btn_frame,
            text="⏸ Pozastaviť (Ctrl+Alt+M)" if self.cfg.get("enabled", True) else "▶ Spustiť (Ctrl+Alt+M)",
            command=self.toggle_enabled,
            bg="#2E7D32" if self.cfg.get("enabled", True) else "#C62828",
            fg="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=6,
        )
        self.toggle_btn.pack(side=tk.LEFT)

        tk.Button(
            btn_frame,
            text="🗕 Skryť okno (beží na pozadí)",
            command=self.hide_settings_window,
            bg="#37474F",
            fg="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=10,
            pady=6,
        ).pack(side=tk.LEFT, padx=8)

        tk.Button(
            btn_frame,
            text="✖ Ukončiť",
            command=self.quit_app,
            bg="#B71C1C",
            fg="#FFFFFF",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            padx=12,
            pady=6,
        ).pack(side=tk.RIGHT)

        # Automaticky prispôsobíme veľkosť okna tak, aby sa žiadne prvky neorezali
        self.win.update_idletasks()
        win_w = max(560, self.win.winfo_reqwidth() + 8)
        win_h = self.win.winfo_reqheight() + 4
        self.win.geometry(f"{win_w}x{win_h}")

    def _add_slider(self, parent, label_text, var, min_v, max_v, callback):
        row = tk.Frame(parent, bg="#232336")
        row.pack(fill=tk.X, pady=2)
        tk.Label(
            row,
            text=label_text,
            width=18,
            anchor="w",
            bg="#232336",
            fg="#F2F4F8",
            font=("Segoe UI", 9),
        ).pack(side=tk.LEFT)
        scale = tk.Scale(
            row,
            from_=min_v,
            to=max_v,
            orient=tk.HORIZONTAL,
            variable=var,
            command=lambda _: callback(),
            bg="#232336",
            fg="#00E5FF",
            highlightthickness=0,
            troughcolor="#12121C",
            activebackground="#00E5FF",
            bd=0,
            length=220,
        )
        scale.pack(side=tk.RIGHT, fill=tk.X, expand=True)

    def _apply_image_preset(self, seq):
        """Nastaví vybraný reťazec obrázkov a prispôsobí rozostup pre pekné zobrazenie."""
        if int(self.spacing_var.get()) < 26:
            self.spacing_var.set(28)
            self.cfg["spacing"] = 28
        self.text_var.set(seq)

    def _append_symbol(self, sym):
        """Pridá jeden obrázkový symbol na koniec aktuálneho reťazca."""
        self.text_var.set(self.text_var.get() + sym)

    def _pick_custom_image(self):
        """Umožní vybrať vlastný .png alebo .gif obrázok z disku a vloží ho do reťazca."""
        path = filedialog.askopenfilename(
            parent=self.win,
            title="Vyber obrázok (.png alebo .gif)",
            filetypes=[("Obrázky PNG/GIF", "*.png;*.gif"), ("Všetky súbory", "*.*")],
        )
        if path:
            if int(self.spacing_var.get()) < 26:
                self.spacing_var.set(28)
                self.cfg["spacing"] = 28
            self.text_var.set(self.text_var.get() + f"[IMG:{path}]")

    def _pick_color(self):
        c = colorchooser.askcolor(color=self.cfg.get("color", "#00E5FF"), title="Vyber farbu textu")
        if c and c[1]:
            # Zabránime výberu presnej transparentnej farby
            picked = c[1]
            if picked.lower() == self.TRANSPARENT_KEY.lower():
                picked = "#000000"
            self.cfg["color"] = picked
            self.color_btn.configure(bg=picked)
            self.rainbow_var.set(False)
            self._on_settings_change()

    def _on_text_change(self, *args):
        if not hasattr(self, "size_var"):
            return
        self.cfg["text"] = self.text_var.get()
        self.cfg["font_family"] = self.font_var.get()
        self.cfg["font_size"] = int(self.size_var.get())
        self.cfg["font_bold"] = bool(self.bold_var.get())
        self.cfg["font_italic"] = bool(self.italic_var.get())
        save_config(self.cfg)
        self.rebuild_nodes()

    def _on_settings_change(self, *args):
        if not hasattr(self, "spacing_var"):
            return
        old_rainbow = self.cfg.get("rainbow", False)
        self.cfg["mode"] = self.mode_var.get()
        self.cfg["hide_when_idle"] = bool(self.hide_idle_var.get())
        self.cfg["rainbow"] = bool(self.rainbow_var.get())
        self.cfg["show_shadow"] = bool(self.shadow_var.get())
        self.cfg["spacing"] = int(self.spacing_var.get())
        self.cfg["smoothness"] = max(0.05, float(self.speed_var.get()) / 100.0)
        self.cfg["wave_amplitude"] = float(self.wave_var.get())
        save_config(self.cfg)
        if old_rainbow != self.cfg["rainbow"]:
            self.rebuild_nodes()
        # Pri zmene režimu vyčistíme prípadné častice z iného režimu
        for p in self.spawned_particles:
            self.canvas.delete(p["txt_id"])
            if p["sh_id"]:
                self.canvas.delete(p["sh_id"])
        self.spawned_particles.clear()

    def toggle_enabled(self):
        self.cfg["enabled"] = not self.cfg.get("enabled", True)
        save_config(self.cfg)
        if self.cfg["enabled"]:
            self.toggle_btn.configure(text="⏸ Pozastaviť (Ctrl+Alt+M)", bg="#2E7D32")
            self.rebuild_nodes()
        else:
            self.toggle_btn.configure(text="▶ Spustiť (Ctrl+Alt+M)", bg="#C62828")

    def hide_settings_window(self):
        """Skryje ovládacie okno do System Tray (kurzor beží ďalej, okno sa dá vyvolať cez System Tray alebo Ctrl+Alt+K)."""
        self.win.withdraw()

    def show_settings_window(self):
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def quit_app(self):
        self.running = False
        if hasattr(self, "tray") and self.tray:
            self.tray.remove()
        save_config(self.cfg)
        global _app_mutex
        if "_app_mutex" in globals() and _app_mutex:
            try:
                kernel32.CloseHandle(_app_mutex)
            except Exception:
                pass
            _app_mutex = None
        self.root.destroy()

    # ========================================================================
    # Kontrola a inštalácia aktualizácií z GitHub Releases
    # ========================================================================
    def _set_update_btn_state(self, checking):
        if hasattr(self, "update_btn") and self.update_btn.winfo_exists():
            if checking:
                self.update_btn.configure(text="⏳ Kontrolujem...", state=tk.DISABLED)
            else:
                self.update_btn.configure(text="🔄 Aktualizovať", state=tk.NORMAL)

    def check_for_updates(self, manual=False):
        if self.update_in_progress:
            return
        self.update_in_progress = True
        if manual:
            self._set_update_btn_state(True)

        def worker():
            try:
                rel = fetch_latest_release(timeout=8)
                self.root.after(0, lambda: self._on_update_checked(rel, manual, None))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._on_update_checked(None, manual, str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_checked(self, rel, manual, err_msg):
        self._set_update_btn_state(False)
        if err_msg:
            self.update_in_progress = False
            if manual:
                messagebox.showwarning(
                    f"{APP_NAME} – Aktualizácia",
                    f"Nepodarilo sa skontrolovať aktualizácie.\nSkontroluj pripojenie k internetu.\n\nDetail: {err_msg}",
                    parent=self.win if self.win.winfo_viewable() else None,
                )
            return

        if not rel or not rel.get("version"):
            self.update_in_progress = False
            if manual:
                messagebox.showinfo(
                    f"{APP_NAME} – Aktualizácia",
                    f"Používaš aktuálnu verziu v{APP_VERSION}.",
                    parent=self.win if self.win.winfo_viewable() else None,
                )
            return

        if parse_version_tuple(rel["version"]) <= parse_version_tuple(APP_VERSION):
            self.update_in_progress = False
            if manual:
                messagebox.showinfo(
                    f"{APP_NAME} – Aktualizácia",
                    f"Používaš najnovšiu verziu (v{APP_VERSION}).",
                    parent=self.win if self.win.winfo_viewable() else None,
                )
            return

        notes = rel.get("notes", "")
        if len(notes) > 300:
            notes = notes[:297] + "..."
        notes_block = f"\n\nNovinky:\n{notes}" if notes else ""
        ask = messagebox.askyesno(
            f"{APP_NAME} – Nová verzia v{rel['version']}",
            f"Je dostupná nová verzia v{rel['version']} (aktuálna: v{APP_VERSION}).{notes_block}\n\n"
            "Chceš aktualizáciu stiahnuť a nainštalovať teraz?",
            parent=self.win if self.win.winfo_viewable() else None,
        )
        if not ask:
            self.update_in_progress = False
            return

        self._download_and_install_update(rel)

    def _download_and_install_update(self, rel):
        prog_win = tk.Toplevel(self.root)
        prog_win.title(f"{APP_NAME} – Sťahovanie aktualizácie")
        prog_win.geometry("380x130")
        prog_win.resizable(False, False)
        prog_win.configure(bg="#181824")
        if os.path.exists(ICON_PATH):
            try:
                prog_win.iconbitmap(ICON_PATH)
            except Exception:
                pass

        lbl = tk.Label(
            prog_win,
            text=f"Sťahujem verziu v{rel['version']}...",
            font=("Segoe UI", 10, "bold"),
            bg="#181824",
            fg="#F2F4F8",
        )
        lbl.pack(pady=(18, 10), padx=16)

        bar = ttk.Progressbar(prog_win, mode="determinate", length=330, maximum=100)
        bar.pack(pady=(0, 8), padx=16)

        pct_lbl = tk.Label(
            prog_win,
            text="0 %",
            font=("Segoe UI", 9),
            bg="#181824",
            fg="#00E5FF",
        )
        pct_lbl.pack()

        safe_ver = "".join(c for c in rel["version"] if c.isalnum() or c in "._-") or "latest"
        temp_dir = os.environ.get("TEMP") or os.path.expanduser("~")
        target_exe = os.path.join(temp_dir, f"text_kurzor_Setup_{safe_ver}.exe")

        def update_ui(pct, text_status=None):
            if not prog_win.winfo_exists():
                return
            bar["value"] = pct
            pct_lbl.configure(text=f"{pct:.0f} %")
            if text_status:
                lbl.configure(text=text_status)

        def download_worker():
            try:
                req = urllib.request.Request(
                    rel["url"],
                    headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
                )
                hasher = hashlib.sha256()
                total_size = rel.get("size") or 0
                downloaded = 0

                with urllib.request.urlopen(req, timeout=30) as resp:
                    if not total_size:
                        cl = resp.headers.get("Content-Length")
                        if cl and cl.isdigit():
                            total_size = int(cl)
                    with open(target_exe, "wb") as out_f:
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out_f.write(chunk)
                            hasher.update(chunk)
                            downloaded += len(chunk)
                            if total_size > 0:
                                pct = min(100.0, downloaded * 100.0 / total_size)
                                self.root.after(0, lambda p=pct: update_ui(p))

                if rel.get("size") and downloaded != rel["size"]:
                    raise ValueError(f"Neúplné stiahnutie ({downloaded} / {rel['size']} B).")

                expected_sha = rel.get("sha256")
                if expected_sha and hasher.hexdigest().lower() != expected_sha.lower():
                    raise ValueError("Kontrolný súčet SHA-256 stiahnutého inštalátora nesedí.")

                self.root.after(0, lambda: self._launch_installer_and_exit(prog_win, target_exe))
            except Exception as exc:
                try:
                    if os.path.exists(target_exe):
                        os.remove(target_exe)
                except Exception:
                    pass
                self.root.after(0, lambda e=exc: self._on_download_failed(prog_win, str(e)))

        threading.Thread(target=download_worker, daemon=True).start()

    def _on_download_failed(self, prog_win, err_msg):
        if prog_win.winfo_exists():
            prog_win.destroy()
        self.update_in_progress = False
        messagebox.showerror(
            f"{APP_NAME} – Chyba aktualizácie",
            f"Aktualizáciu sa nepodarilo stiahnuť alebo overiť:\n{err_msg}",
            parent=self.win if self.win.winfo_viewable() else None,
        )

    def _launch_installer_and_exit(self, prog_win, installer_path):
        try:
            if prog_win.winfo_exists():
                prog_win.destroy()
            creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            subprocess.Popen(
                [
                    installer_path,
                    "/VERYSILENT",
                    "/SUPPRESSMSGBOXES",
                    "/NORESTART",
                    "/CLOSEAPPLICATIONS",
                ],
                creationflags=creation_flags,
            )
            self.quit_app()
        except Exception as exc:
            self.update_in_progress = False
            messagebox.showerror(
                f"{APP_NAME} – Chyba aktualizácie",
                f"Nepodarilo sa spustiť inštalátor:\n{exc}",
            )

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    # Mutex pre detekciu bežiacej aplikácie v inštalátore (Inno Setup AppMutex)
    _app_mutex = None
    try:
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        _app_mutex = kernel32.CreateMutexW(None, False, "text_kurzor_AppMutex")
    except Exception:
        pass

    app = CursorTextApp()
    app.run()
