#!/usr/bin/env python3
"""Deterministic editorial cover: dark wafer/chip motif with a steep descending trace.

Used when the AI image generator is unavailable (quota/429). No logos, no faces, no text.
"""
import random
import sys

from PIL import Image, ImageDraw, ImageFilter

OUT = sys.argv[1] if len(sys.argv) > 1 else "cover.png"
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1612
W, H = 1600, 900
rng = random.Random(SEED)

# --- base background: near-black with a cool teal pool of light -------------
base = Image.new("RGB", (W, H), (5, 6, 8))
d = ImageDraw.Draw(base)
for y in range(H):
    t = abs(y / H - 0.55)
    shade = int(9 + 14 * (1 - t * 1.8))
    d.line([(0, y), (W, y)], fill=(shade, shade + 2, shade + 4))

pool = Image.new("RGB", (W, H), (0, 0, 0))
pd = ImageDraw.Draw(pool)
for r in range(720, 0, -10):
    a = int(46 * (1 - r / 720) ** 2)
    pd.ellipse([1060 - r, 470 - r * 0.62, 1060 + r, 470 + r * 0.62], fill=(0, a // 2, int(a * 0.75)))
base = Image.blend(base, Image.blend(base, pool, 0.7), 0.9)

# --- out-of-focus highlights -------------------------------------------------
bokeh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
bd = ImageDraw.Draw(bokeh)
for _ in range(34):
    x = rng.randint(0, W)
    y = rng.randint(0, H)
    r = rng.randint(6, 26)
    bd.ellipse([x - r, y - r, x + r, y + r], fill=(90, 210, 190, rng.randint(8, 26)))
bokeh = bokeh.filter(ImageFilter.GaussianBlur(7))
base = Image.alpha_composite(base.convert("RGBA"), bokeh).convert("RGB")

# --- floor reflection plane --------------------------------------------------
floor_y = 690
sheen = Image.new("RGBA", (W, H), (0, 0, 0, 0))
sd = ImageDraw.Draw(sheen)
for i in range(60):
    a = int(26 * (1 - i / 60) ** 2)
    sd.line([(0, floor_y + i * 3), (W, floor_y + i * 3)], fill=(20, 60, 58, a))
base = Image.alpha_composite(base.convert("RGBA"), sheen).convert("RGB")

# --- silicon wafer, tilted, floating above the floor -------------------------
wafer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
wd = ImageDraw.Draw(wafer)
wx, wy, ww, wh = 1080, 420, 900, 430
# body with subtle vertical gradient
for i in range(wh):
    t = i / wh
    c = (int(24 + 16 * (1 - t)), int(32 + 20 * (1 - t)), int(34 + 20 * (1 - t)))
    y = wy - wh // 2 + i
    half = (ww / 2) * (1 - ((i - wh / 2) / (wh / 2)) ** 2) ** 0.5
    wd.line([(wx - half, y), (wx + half, y)], fill=c + (255,))
# rim light on the upper edge
wd.arc([wx - ww // 2, wy - wh // 2, wx + ww // 2, wy + wh // 2], 185, 355,
       fill=(150, 245, 212, 235), width=5)
wd.arc([wx - ww // 2, wy - wh // 2, wx + ww // 2, wy + wh // 2], 5, 175,
       fill=(40, 120, 110, 150), width=3)
# die grid in perspective
for i in range(-4, 5):
    x0 = wx + i * 76
    wd.line([(x0 - 40, wy - 170), (x0 + 60, wy + 170)], fill=(105, 175, 165, 60), width=1)
for j in range(-2, 3):
    y0 = wy + j * 66
    wd.line([(wx - 400, y0 + 92), (wx + 400, y0 - 92)], fill=(105, 175, 165, 55), width=1)
for i in range(5):
    for j in range(3):
        bx = wx - 205 + i * 100 + rng.randint(-4, 4)
        by = wy - 92 + j * 74 + rng.randint(-4, 4)
        wd.rounded_rectangle([bx, by, bx + 62, by + 44], radius=4,
                             outline=(150, 245, 210, 135), width=2)
        wd.rounded_rectangle([bx + 9, by + 9, bx + 53, by + 35], radius=3,
                             fill=(18, 62, 54, 220))
wafer = wafer.filter(ImageFilter.GaussianBlur(0.7))

# reflection of the wafer on the floor
ref = wafer.transpose(Image.FLIP_TOP_BOTTOM).resize((W, H))
ref = ref.filter(ImageFilter.GaussianBlur(9))
mask = Image.new("L", (W, H), 0)
md = ImageDraw.Draw(mask)
for i in range(150):
    a = int(70 * (1 - i / 150) ** 2)
    md.line([(0, 600 + i * 2), (W, 600 + i * 2)], fill=a)
base = Image.composite(ref.convert("RGB"), base, mask)
base = Image.alpha_composite(base.convert("RGBA"), wafer).convert("RGB")

# --- steep descending trace --------------------------------------------------
trace = Image.new("RGBA", (W, H), (0, 0, 0, 0))
td = ImageDraw.Draw(trace)
pts = [(110, 180), (300, 216), (470, 286), (620, 330), (760, 402), (900, 476),
       (1030, 560), (1160, 636), (1300, 700), (1480, 772)]
td.line(pts, fill=(150, 255, 214, 255), width=5, joint="curve")
for p in pts:
    td.ellipse([p[0] - 5, p[1] - 5, p[0] + 5, p[1] + 5], fill=(235, 255, 245, 255))
gt = trace.filter(ImageFilter.GaussianBlur(16))
base = Image.alpha_composite(base.convert("RGBA"), gt).convert("RGB")
base = Image.alpha_composite(base.convert("RGBA"), trace).convert("RGB")

# --- light streaks + vignette + grain ---------------------------------------
streaks = Image.new("RGBA", (W, H), (0, 0, 0, 0))
st = ImageDraw.Draw(streaks)
for _ in range(22):
    x = rng.randint(0, W)
    y = rng.randint(0, H)
    ln = rng.randint(80, 260)
    st.line([(x, y), (x + ln, y - ln // 3)], fill=(110, 200, 185, rng.randint(5, 13)), width=1)
base = Image.alpha_composite(base.convert("RGBA"), streaks).convert("RGB")

vig = Image.new("L", (W, H), 0)
ImageDraw.Draw(vig).ellipse([-W * 0.22, -H * 0.32, W * 1.22, H * 1.32], fill=255)
vig = vig.filter(ImageFilter.GaussianBlur(190))
base = Image.composite(base, Image.new("RGB", (W, H), (0, 0, 0)), vig)

px = base.load()
for _ in range(110000):
    x = rng.randrange(W)
    y = rng.randrange(H)
    r, g, b = px[x, y]
    n = rng.randint(-6, 6)
    px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))

base.save(OUT, optimize=True)
print(OUT, base.size)
