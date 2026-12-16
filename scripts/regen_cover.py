#!/usr/bin/env python3
"""Regenerate one post's dedicated cover image with Gemini, retrying on 429/503.

Usage:
    GEMINI_API_KEY=... python scripts/regen_cover.py <post-stem> "<image prompt>"

Writes assets/covers/<post-stem>.png and leaves the commit to the caller.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_post as g  # noqa: E402

stem = sys.argv[1]
prompt = sys.argv[2]
out = g.BASE_DIR / "assets" / "covers" / f"{stem}.png"

if not g.API_KEY:
    print("GEMINI_API_KEY is missing.")
    sys.exit(1)

for attempt in range(1, 6):
    if g.generate_cover_image(prompt, out):
        print(f"cover written: {out.relative_to(g.BASE_DIR)} ({out.stat().st_size} bytes)")
        sys.exit(0)
    wait = 20 * attempt
    print(f"  · cover attempt {attempt}/5 failed; waiting {wait}s")
    time.sleep(wait)

print("cover generation failed after 5 attempts")
sys.exit(1)
