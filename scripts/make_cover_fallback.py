#!/usr/bin/env python3
"""Deterministic editorial cover (v2): macro-style silicon wafer on a dark reflective
surface with a cool rim light and a falling market trace in the background.

Used when the AI image generator is unavailable (quota/429).
No logos, no real faces, no text.
"""
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = sys.argv[1] if len(sys.argv) > 1 else "cover.png"
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1612
W, H = 1600, 900
rng = np.random.default_rng(SEED)

yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
nx = xx / W
ny = yy / H


def smooth(t):
    return np.clip(t, 0, 1) ** 2 * (3 - 2 * np.clip(t, 0, 1))


# --- background: near-black with a cool pool of light on the right ----------
img = np.zeros((H, W, 3), dtype=np.float32)
img[..., 0] = 5
img[..., 1] = 7
img[..., 2] = 9

pool = np.exp(-(((nx - 0.66) ** 2) / 0.14 + ((ny - 0.44) ** 2) / 0.10))
img[..., 1] += pool * 26
img[..., 2] += pool * 32
img[..., 0] += pool * 6

# faint vertical falloff so the bottom reads as a floor going dark
img *= (1 - 0.35 * smooth((ny - 0.55) / 0.45))[..., None]

# --- glossy floor band ------------------------------------------------------
floor_top = 0.62
band = smooth((ny - floor_top) / 0.10) * (1 - smooth((ny - 0.92) / 0.12))
img[..., 1] += band * 10
img[..., 2] += band * 14

base = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB").convert("RGBA")

# --- silicon wafer (macro, tilted) -----------------------------------------
cx, cy, rx, ry = 1050.0, 430.0, 470.0, 250.0
u = (xx - cx) / rx
v = (yy - cy) / ry
r = np.sqrt(u ** 2 + v ** 2)

insideness = np.clip((1 - r) * 12, 0, 1)
if insideness.max() > 0:
    # metallic body: brightest toward the upper-left, falling to the lower-right
    lit = np.clip(0.95 - 0.55 * (u * 0.55 + v * 0.45), 0, 1.4)
    body = np.stack([
        18 + 42 * lit,
        26 + 60 * lit,
        30 + 62 * lit,
    ], axis=-1)
    # radial rings of a wafer
    rings = (0.5 + 0.5 * np.cos(r * 38)) * 6
    body += rings[..., None]
    # specular sweep
    spec = np.exp(-(((u + 0.35) ** 2) / 0.05 + ((v + 0.55) ** 2) / 0.03))
    body += (spec * 70)[..., None]
    # rim light
    rim = np.exp(-((r - 1.0) ** 2) / 0.00035)
    body += np.stack([rim * 60, rim * 190, rim * 150], axis=-1)
    img2 = np.asarray(base.convert("RGB")).astype(np.float32)
    img2 = img2 * (1 - insideness[..., None]) + body * insideness[..., None]
    base = Image.fromarray(np.clip(img2, 0, 255).astype(np.uint8), "RGB").convert("RGBA")

# --- die grid in perspective ----------------------------------------------
die = Image.new("RGBA", (W, H), (0, 0, 0, 0))
dd = ImageDraw.Draw(die)


def project(gx, gy):
    """grid coords in [-1,1] -> tilted wafer coords"""
    tilt = 0.30
    X = gx * 0.82 + gy * 0.0
    Y = gy * 0.92 + gx * tilt * 0.35
    return cx + X * rx, cy + Y * ry


for i in range(-4, 5):
    gx = i / 4.6
    p0 = project(gx, -1.0)
    p1 = project(gx, 1.0)
    dd.line([p0, p1], fill=(120, 200, 190, 46), width=1)
for j in range(-3, 4):
    gy = j / 3.6
    p0 = project(-1.0, gy)
    p1 = project(1.0, gy)
    dd.line([p0, p1], fill=(120, 200, 190, 40), width=1)

for i in range(-3, 4):
    for j in range(-2, 3):
        gx = (i + 0.5) / 3.7
        gy = (j + 0.5) / 2.9
        x, y = project(gx, gy)
        w_, h_ = 52, 34
        dd.rounded_rectangle([x - w_ / 2, y - h_ / 2, x + w_ / 2, y + h_ / 2],
                             radius=4, outline=(150, 245, 214, 110), width=2)
        dd.rounded_rectangle([x - w_ / 2 + 8, y - h_ / 2 + 8, x + w_ / 2 - 8, y + h_ / 2 - 8],
                             radius=3, fill=(16, 54, 48, 170))
die = die.filter(ImageFilter.GaussianBlur(0.7))
base = Image.alpha_composite(base, die)

# --- shadow + floor reflection of the wafer -------------------------------
shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
sd = ImageDraw.Draw(shadow)
sd.ellipse([cx - rx * 1.05, cy + ry * 0.55, cx + rx * 1.05, cy + ry * 1.55], fill=(0, 0, 0, 190))
shadow = shadow.filter(ImageFilter.GaussianBlur(45))
base = Image.composite(Image.new("RGBA", (W, H), (0, 0, 0, 255)), Image.new("RGBA", (W, H), (0, 0, 0, 0)), shadow.split()[3]) \
    if False else base
base = Image.alpha_composite(base, shadow)

mask = Image.new("L", (W, H), 0)
ImageDraw.Draw(mask).rectangle([0, int(cy + ry * 0.9), W, H], fill=255)
mask = mask.filter(ImageFilter.GaussianBlur(40))
squash = base.transpose(Image.FLIP_TOP_BOTTOM).filter(ImageFilter.GaussianBlur(7))
ref_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
ref_layer.paste(squash, (0, 0))
refl = Image.composite(ref_layer, Image.new("RGBA", (W, H), (0, 0, 0, 0)), mask)
refl.putalpha(refl.split()[3].point(lambda a: int(a * 0.35)))
base = Image.alpha_composite(base, refl)

# --- falling market trace, behind the wafer, low opacity -------------------
trace = Image.new("RGBA", (W, H), (0, 0, 0, 0))
td = ImageDraw.Draw(trace)
pts = [(70, 120), (250, 150), (420, 210), (560, 236), (690, 300), (800, 350),
       (900, 430), (1010, 500), (1120, 600), (1250, 660), (1400, 720), (1530, 770)]
td.line(pts, fill=(120, 230, 200, 70), width=3, joint="curve")
trace_glow = trace.filter(ImageFilter.GaussianBlur(10))
base = Image.alpha_composite(base, trace_glow)
base = Image.alpha_composite(base, trace)

# --- out-of-focus highlights + dust ---------------------------------------
bokeh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
bd = ImageDraw.Draw(bokeh)
for _ in range(46):
    x = int(rng.integers(0, W))
    y = int(rng.integers(0, H))
    rad = int(rng.integers(5, 30))
    bd.ellipse([x - rad, y - rad, x + rad, y + rad],
               fill=(90, 215, 195, int(rng.integers(10, 34))))
bokeh = bokeh.filter(ImageFilter.GaussianBlur(6))
base = Image.alpha_composite(base, bokeh)

# --- vignette + grain ------------------------------------------------------
vig = np.clip(1.15 - 1.05 * (((nx - 0.5) ** 2) / 0.42 + ((ny - 0.48) ** 2) / 0.55), 0, 1)
arr = np.clip(np.asarray(base.convert("RGB")).astype(np.float32) * vig[..., None] * 1.06, 0, 255)
out_img = Image.fromarray(arr.astype(np.uint8), "RGB")

# sparse film grain (full-frame noise would bloat the PNG)
grain = Image.new("L", (W, H), 0)
gpx = grain.load()
for _ in range(120000):
    gpx[int(rng.integers(0, W)), int(rng.integers(0, H))] = int(rng.integers(0, 70))
grain = grain.filter(ImageFilter.GaussianBlur(0.6))
out_img = Image.composite(out_img.point(lambda v: min(255, int(v * 1.06) + 4)), out_img, grain)
out_img.save(OUT, optimize=True)
print(OUT, (W, H))
