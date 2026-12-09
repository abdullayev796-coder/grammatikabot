"""Ulashish uchun natija kartasi (PNG). Faqat lotin harflari, shuning uchun alohida shrift fayli kerak emas."""
import io

from PIL import Image, ImageDraw, ImageFont

from content import CRIT, CRIT_UZ, level_of


def _font(size):
    return ImageFont.load_default(size=size)


def make_card(name: str, overall: int, scores: dict, date_str: str) -> bytes:
    W, H = 1000, 560
    img = Image.new("RGB", (W, H))
    px = ImageDraw.Draw(img)
    for y in range(H):  # vertikal gradient
        t = y / H
        px.line([(0, y), (W, y)], fill=(int(14 + 20 * t), int(60 - 20 * t), int(80 - 10 * t)))
    d = ImageDraw.Draw(img)
    d.text((50, 36), "Arab tili - gapirish tahlili", font=_font(34), fill=(255, 255, 255))
    d.text((50, 84), f"{name[:28]}  |  {date_str}", font=_font(22), fill=(170, 210, 220))
    # ball doirasi
    cx, cy, r = 220, 320, 130
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(244, 211, 94), width=10)
    d.text((cx, cy - 20), str(overall), font=_font(110), fill=(255, 255, 255), anchor="mm")
    d.text((cx, cy + 62), "/ 100", font=_font(26), fill=(170, 210, 220), anchor="mm")
    d.rounded_rectangle([cx - 70, cy + r + 18, cx + 70, cy + r + 62], radius=20, fill=(244, 211, 94))
    d.text((cx, cy + r + 40), f"Daraja {level_of(overall)}", font=_font(26), fill=(20, 40, 50), anchor="mm")
    # mezon chiziqlari
    x0, y0, bw = 440, 160, 450
    shown = [k for k in CRIT if scores.get(k) is not None]
    for i, k in enumerate(shown):
        y = y0 + i * 70
        v = int(scores[k])
        d.text((x0, y), CRIT_UZ[k], font=_font(26), fill=(255, 255, 255))
        d.text((x0 + bw, y), str(v), font=_font(26), fill=(244, 211, 94), anchor="ra")
        d.rounded_rectangle([x0, y + 38, x0 + bw, y + 52], radius=7, fill=(40, 90, 105))
        d.rounded_rectangle([x0, y + 38, x0 + max(14, bw * v // 100), y + 52], radius=7, fill=(42, 157, 143))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
