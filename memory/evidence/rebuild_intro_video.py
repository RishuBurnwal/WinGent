"""BUG-016: rebuild WinGent/ui/intro_animation.mp4 with WinGent branding.

Reads the original 2280x1344 60 fps 400-frame video, keeps the bot animation
untouched, and replaces the central text band (y 618..744) with a fresh intro:
  ��� 1.50-2.05 s  "Automatic Computer use agent" rises in, holds to 3.25 s
  ��� 3.25-3.72 s  tagline shrinks/fades (collapses)
  ��� 3.55-4.30 s  "WinGent" scales/fades in
  ��� 4.50-5.50 s  a light shimmer sweeps across "WinGent"
  ��� 5.75-6.55 s  "WinGent" fades out to white (splash hand-off unchanged)
Usage: rebuild_intro_video.py <input.mp4> <output.mp4> [preview_dir]
"""
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, FRAMES = 2280, 1344, 60, 400
BAND_Y0, BAND_Y1 = 618, 744
BH = BAND_Y1 - BAND_Y0
CY = 677.5 - BAND_Y0          # old text band centre: 647..708
GRAY = 158
FONT_REG = r"C:\Windows\Fonts\segoeui.ttf"
TAG = "Automatic Computer use agent"
BRAND = "WinGent"


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


def make_mask(text, size):
    img = Image.new("L", (W, BH), 0)
    d = ImageDraw.Draw(img)
    ft = ImageFont.truetype(FONT_REG, size)
    d.text((W / 2, CY), text, fill=255, font=ft, anchor="mm")
    return np.asarray(img, dtype=np.float32) / 255.0


def warp_center(mask, scale=1.0, dy=0.0):
    if abs(scale - 1.0) < 1e-4 and abs(dy) < 1e-4:
        return mask
    M = np.float32([[scale, 0, W / 2 * (1 - scale)], [0, scale, CY * (1 - scale) + dy]])
    return cv2.warpAffine(mask, M, (W, BH), flags=cv2.INTER_LINEAR, borderValue=0)


def text_band(t, tag_mask, brand_mask):
    # Start from pure white band (also erases the old baked AutoCua text).
    dark = np.zeros((BH, W), dtype=np.float32)  # 0 = white, 1 = full text darkness
    # Tagline
    if 1.50 <= t < 3.80:
        ti = smooth((t - 1.50) / 0.55)
        m = warp_center(tag_mask, dy=(1.0 - ti) * 20.0)
        a = ti
        if t > 3.25:
            p = smooth((t - 3.25) / 0.47)
            a *= (1.0 - p)
            m = warp_center(tag_mask, scale=1.0 - 0.28 * p, dy=(1.0 - ti) * 20.0)
        dark = np.maximum(dark, a * m)
    # Brand
    if t >= 3.55:
        pi = smooth((t - 3.55) / 0.75)
        a = pi
        scale = 0.82 + 0.18 * pi
        if t > 5.75:
            pf = smooth((t - 5.75) / 0.80)
            a *= (1.0 - pf)
        m = warp_center(brand_mask, scale=scale)
        if 4.50 <= t <= 5.50:
            xc = 960.0 + ((t - 4.50) / 1.0) * (1320.0 - 960.0)
            xs = np.arange(W, dtype=np.float32)
            boost = 0.75 * np.exp(-((xs - xc) / 55.0) ** 2)
            col = GRAY + (238.0 - GRAY) * boost           # sheen lightens text
            b = (255.0 - col)[None, :] * (a * m)          # darkness per column
            dark = np.maximum(dark, b / (255.0 - GRAY))
        else:
            dark = np.maximum(dark, a * m)
    dark = np.clip(dark, 0.0, 1.0)
    val = 255.0 - (255.0 - GRAY) * dark
    return np.clip(val, 0, 255).astype(np.uint8)


def main():
    inp = Path(sys.argv[1])
    outp = Path(sys.argv[2])
    preview_dir = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    tag_mask = make_mask(TAG, 66)
    brand_mask = make_mask(BRAND, 68)
    # Sanity: rendered text widths/heights match the old band.
    ys, xs = np.where(tag_mask > 0.02)
    print(f"tag mask bbox x {xs.min()}..{xs.max()} y {ys.min() + BAND_Y0}..{ys.max() + BAND_Y0}", flush=True)
    ys, xs = np.where(brand_mask > 0.05)
    print(f"brand mask bbox x {xs.min()}..{xs.max()} y {ys.min() + BAND_Y0}..{ys.max() + BAND_Y0}", flush=True)

    cap = cv2.VideoCapture(str(inp))
    assert cap.isOpened(), "cannot open input"
    w, h = int(cap.get(3)), int(cap.get(4))
    fps = cap.get(cv2.CAP_PROP_FPS)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    print(f"input {w}x{h} fps={fps} frames={n}", flush=True)
    assert (w, h) == (W, H) and int(round(fps)) == FPS and n == FRAMES, (w, h, fps, n)

    outp.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", str(outp)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    max_band_diff_early = 0
    for fi in range(FRAMES):
        ok, fr = cap.read()
        assert ok, f"short read at frame {fi}"
        t = fi / FPS
        if fi <= 62:   # before any text exists (t <= 1.03 s): untouched
            band_old = fr[BAND_Y0:BAND_Y1]
            pass
        band = text_band(t, tag_mask, brand_mask)
        fr[BAND_Y0:BAND_Y1, :, 0] = band
        fr[BAND_Y0:BAND_Y1, :, 1] = band
        fr[BAND_Y0:BAND_Y1, :, 2] = band
        enc.stdin.write(fr.tobytes())
        if fi % 60 == 0:
            print(f"frame {fi}/{FRAMES} t={t:.2f}", flush=True)
    enc.stdin.close()
    code = enc.wait()
    cap.release()
    assert code == 0, f"ffmpeg exit {code}"
    print("ENCODED", outp, outp.stat().st_size, "bytes", flush=True)

    if preview_dir:
        preview_dir.mkdir(parents=True, exist_ok=True)
        pcap = cv2.VideoCapture(str(outp))
        for t in (2.8, 4.0, 5.0, 6.2):
            pcap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, fr = pcap.read()
            assert ok, t
            small = cv2.resize(fr, (760, int(760 * H / W)), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(preview_dir / f"new_{t}.png"), small)
        pcap.release()
        print("PREVIEWS", preview_dir, flush=True)


if __name__ == "__main__":
    main()
