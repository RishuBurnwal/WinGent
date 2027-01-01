"""Replace old AutoCua sweater/wallpaper lettering with WinGent, keeping original art."""
import os
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EV = os.path.join(ROOT, "memory", "evidence")
FONT_BOLD = r"C:\Windows\Fonts\segoeuib.ttf"
FONT_SEMI = r"C:\Windows\Fonts\seguisb.ttf"
FONT_REG = r"C:\Windows\Fonts\segoeui.ttf"


def inpaint(region_bgr, mask, radius):
    return cv2.inpaint(region_bgr, mask.astype(np.uint8) * 255, radius, cv2.INPAINT_TELEA)


def fit_font(path, text, target_w):
    size = 10
    while True:
        font = ImageFont.truetype(path, size)
        box = font.getbbox(text)
        w = box[2] - box[0]
        if w >= target_w:
            return ImageFont.truetype(path, max(8, size - 1))
        size += 1


def draw_gradient_text(rgb, box, text, font, top, bottom, shadow=None, shadow_off=(0, 1), center=None):
    """Draw text centered on center=(x, y) in rgb array; colors are (r,g,b[,a])."""
    x0, y0, x1, y1 = box
    layer = Image.new("L", (x1 - x0, y1 - y0), 0)
    d = ImageDraw.Draw(layer)
    bb = font.getbbox(text)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    cx, cy = center if center else ((x0 + x1) // 2, (y0 + y1) // 2)
    tx = cx - tw // 2 - bb[0]
    ty = cy - th // 2 - bb[1]
    d.text((tx - x0, ty - y0), text, font=font, fill=255)
    mask = np.array(layer).astype(np.float32) / 255.0
    # vertical gradient across actual glyph rows
    rows = np.where(mask.max(axis=1) > 0)[0]
    gy = np.zeros_like(mask)
    if len(rows):
        top_r, bot_r = rows.min(), rows.max()
        for r in range(top_r, bot_r + 1):
            t = (r - top_r) / max(1, bot_r - top_r)
            gy[r, :] = t
    tcol = np.array(top[:3], dtype=np.float32)
    bcol = np.array(bottom[:3], dtype=np.float32)
    grad = tcol[None, None, :] + (bcol - tcol)[None, None, :] * gy[:, :, None]
    sub = rgb[y0:y1, x0:x1].astype(np.float32)
    if shadow:
        s = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
        dx, dy = shadow_off
        ys, xs = np.where(mask > 0)
        ys2, xs2 = ys + dy, xs + dx
        ok = (ys2 >= 0) & (ys2 < s.shape[0]) & (xs2 >= 0) & (xs2 < s.shape[1])
        np.maximum.at(s, (ys2[ok], xs2[ok]), mask[ys[ok], xs[ok]])
        sa = s[:, :, None] * (shadow[3] if len(shadow) > 3 else 1.0)
        sc = np.array(shadow[:3], dtype=np.float32)[None, None, :]
        sub = sub * (1 - sa) + sc * sa
    a = mask[:, :, None]
    sub = sub * (1 - a) + grad * a
    rgb[y0:y1, x0:x1] = np.clip(sub, 0, 255).astype(np.uint8)


def patch_gold_image(path, bbox, region, font_path, target_w, out_fmt, save_alpha=True):
    im = Image.open(path)
    rgba = im.convert("RGBA")
    rgb = np.array(rgba.convert("RGB"))
    x0, y0, x1, y1 = region
    reg = rgb[y0:y1, x0:x1].astype(np.int32)
    R, G, B = reg[..., 0], reg[..., 1], reg[..., 2]
    gold = (R > 140) & (G > 100) & (B < G + 15) & ((R - B) > 35)
    # dark letter outline/antialias around gold
    gold = cv2.dilate(gold.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=1).astype(bool)
    cleaned = inpaint(cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2BGR), gold, 4)
    rgb[y0:y1, x0:x1] = cv2.cvtColor(cleaned, cv2.COLOR_BGR2RGB)
    bx0, by0, bx1, by1 = bbox
    font = fit_font(font_path, "WinGent", target_w)
    draw_gradient_text(rgb, region, "WinGent", font,
                       top=(249, 226, 176), bottom=(201, 160, 92),
                       shadow=(72, 50, 70, 0.55), shadow_off=(0, 1),
                       center=((bx0 + bx1) // 2, (by0 + by1) // 2))
    out = Image.fromarray(rgb, "RGB").convert("RGBA")
    if save_alpha:
        out.putalpha(rgba.getchannel("A"))
    if out_fmt == "WEBP":
        out.save(path, "WEBP", quality=92, method=6)
    else:
        out.save(path, "PNG", optimize=True)
    im2 = Image.open(path)
    print("patched", path, im2.size, im2.mode)


def patch_wallpaper(path):
    rgb = np.array(Image.open(path).convert("RGB"))
    region = (1140, 1065, 1580, 1170)
    x0, y0, x1, y1 = region
    reg = rgb[y0:y1, x0:x1].astype(np.int32)
    dark = reg.mean(axis=2) < 175
    dark = cv2.dilate(dark.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=2).astype(bool)
    cleaned = inpaint(cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2BGR), dark, 6)
    rgb[y0:y1, x0:x1] = cv2.cvtColor(cleaned, cv2.COLOR_BGR2RGB)
    font = fit_font(FONT_REG, "WinGent", 344)
    draw_gradient_text(rgb, region, "WinGent", font,
                       top=(108, 24, 37), bottom=(108, 24, 37),
                       center=(1348, 1116))
    Image.fromarray(rgb, "RGB").save(path, "JPEG", quality=95)
    print("patched", path, Image.open(path).size)


def main():
    patch_gold_image(os.path.join(ROOT, "WinGent", "ui", "bots", "wingent.webp"),
                     (332, 458, 385, 469), (318, 448, 404, 480), FONT_SEMI, 58, "WEBP")
    patch_gold_image(os.path.join(ROOT, "WinGent", "logo", "wingent-bots.png"),
                     (2516, 904, 2612, 924), (2490, 888, 2645, 940), FONT_SEMI, 108, "PNG")
    patch_wallpaper(os.path.join(ROOT, "WinGent", "logo", "agent_screen_wallpaper.jpg"))
    # before/after inspection crops
    im = Image.open(os.path.join(ROOT, "WinGent", "ui", "bots", "wingent.webp")).convert("RGB")
    im.crop((260, 370, 460, 530)).resize((800, 640), Image.LANCZOS).save(os.path.join(EV, "BUG-019-after-bot.png"))
    im2 = Image.open(os.path.join(ROOT, "WinGent", "logo", "wingent-bots.png")).convert("RGB")
    im2.crop((2250, 780, 2800, 1020)).resize((1100, 480), Image.LANCZOS).save(os.path.join(EV, "BUG-019-after-bots.png"))
    im3 = Image.open(os.path.join(ROOT, "WinGent", "logo", "agent_screen_wallpaper.jpg")).convert("RGB")
    w, h = im3.size
    im3.crop((int(w * .25), int(h * .35), int(w * .75), int(h * .68))).resize((680, 336), Image.LANCZOS).save(os.path.join(EV, "BUG-019-after-wallpaper.jpg"), quality=90)


if __name__ == "__main__":
    main()
