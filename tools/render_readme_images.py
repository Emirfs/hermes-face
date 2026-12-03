#!/usr/bin/env python3
"""Render the README images in docs/images/ from the real face engine (host/face_render.py).

Every picture is produced by the same FaceEngine that streams frames to the OLED, so the
images show exactly what the 128x64 SSD1306 displays. Frames are scaled up with
nearest-neighbour and tinted like a blue/white OLED panel.

    python tools/render_readme_images.py            # writes docs/images/*.png and *.gif
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "host"))
from face_render import MOOD, W, H, simulate  # noqa: E402

OUT = ROOT / "docs" / "images"
ON = (150, 215, 255)     # lit pixel (blue OLED look)
OFF = (8, 14, 24)        # dark panel
BG = (22, 24, 32)        # sheet background
CAPTION = {"working": "~ terminal", "thinking": "~ terminal"}
TITLE = {"music": "> Prelude to a Soul"}


def oled(frame, k=4):
    """1-bit 128x64 frame -> scaled RGB image with OLED colours."""
    mask = frame.convert("L").point(lambda p: 255 if p else 0).resize((W * k, H * k), Image.NEAREST)
    return Image.composite(Image.new("RGB", mask.size, ON), Image.new("RGB", mask.size, OFF), mask)


def last_frame(mood, tired=0):
    return simulate(mood, 2.4, tired, caption=CAPTION.get(mood, ""), title=TITLE.get(mood, ""))[-1]


def sheet(path, moods, k=3, cols=4, tired=0, label=True):
    cw, ch = W * k + 16, H * k + (34 if label else 16)
    rows = (len(moods) + cols - 1) // cols
    out = Image.new("RGB", (cols * cw, rows * ch), BG)
    d = ImageDraw.Draw(out)
    for i, m in enumerate(moods):
        x, y = (i % cols) * cw + 8, (i // cols) * ch + 8
        out.paste(oled(last_frame(m, tired), k), (x, y))
        if label:
            d.text((x, y + H * k + 6), m if tired == 0 else f"{m} (tired {tired})", fill=(200, 205, 215))
    out.save(path)
    return path


def tired_strip(path, k=3):
    out = Image.new("RGB", (4 * (W * k + 16), H * k + 34), BG)
    d = ImageDraw.Draw(out)
    for t in range(4):
        x = t * (W * k + 16) + 8
        out.paste(oled(last_frame("idle", t), k), (x, 8))
        d.text((x, 8 + H * k + 6), f"tired level {t}", fill=(200, 205, 215))
    out.save(path)
    return path


def gif(mood, path, k=3, seconds=3.0, step=2):
    frames = simulate(mood, seconds, 0, caption=CAPTION.get(mood, ""), title=TITLE.get(mood, ""))[::step]
    imgs = [oled(f, k).convert("P", palette=Image.ADAPTIVE, colors=4) for f in frames]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], duration=33 * step, loop=0, optimize=True)
    return path


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    print(sheet(OUT / "faces_sheet.png", list(MOOD)))
    print(tired_strip(OUT / "tired_levels.png"))
    for m in ("idle", "happy", "love", "working", "music", "surprised"):
        print(oled(last_frame(m), 4).save(OUT / f"face_{m}.png") or OUT / f"face_{m}.png")
    for m in ("idle", "talking", "love", "working", "music"):
        print(gif(m, OUT / f"anim_{m}.gif"))


if __name__ == "__main__":
    main()
