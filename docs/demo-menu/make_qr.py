# -*- coding: utf-8 -*-
"""Build the Mithila Cafe QR code + printable table standee (sample for ShortLoop Studio).

Run from this folder:  python make_qr.py
Outputs: qr-menu.png, qr-menu.svg, standee-mithila-cafe.png (+ copies in Downloads/qr-menu-demo)
"""
import shutil
from pathlib import Path

import qrcode
import qrcode.image.svg
from qrcode.constants import ERROR_CORRECT_H
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = HERE.parent / "assets" / "fonts"
OUT_COPY = Path.home() / "Downloads" / "qr-menu-demo"

URL = "https://gautamkr0104.github.io/shortloop-studio/demo-menu/"

CREAM = "#FBF4E9"
CARD = "#FFFDF9"
INK = "#2A1A10"
TERRA = "#C2410C"
TERRA_DARK = "#9A3412"
GOLD = "#FDBA74"
MUTED = "#7A6555"
LINE = "#EADBC8"


def font(name: str, size: int, weight: str | None = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONTS / name), size)
    if weight:
        try:
            f.set_variation_by_name(weight)
        except Exception:
            pass
    return f


def build_qr() -> qrcode.QRCode:
    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_H, box_size=24, border=4)
    qr.add_data(URL)
    qr.make(fit=True)
    return qr


def textured_bg(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h), CREAM)
    d = ImageDraw.Draw(img)
    step = 26
    for y in range(step // 2, h, step):
        for x in range(step // 2, w, step):
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill="#F1E3D1")
    return img


def build_standee(qr_img: Image.Image) -> Image.Image:
    W, H = 1200, 1600
    img = textured_bg(W, H)
    d = ImageDraw.Draw(img)

    # Terracotta header panel with rounded bottom corners
    d.rectangle((0, 0, W, 380), fill=TERRA)
    d.rounded_rectangle((0, 280, W, 560), radius=72, fill=TERRA)

    # Monogram
    cx, cy, r = W // 2, 128, 62
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill="#FFF7ED")
    f_mono = font("BricolageGrotesque.ttf", 74, "Bold")
    d.text((cx, cy - 4), "M", font=f_mono, fill=TERRA_DARK, anchor="mm")

    # Cafe name
    f_name = font("BricolageGrotesque.ttf", 118, "Bold")
    d.text((W // 2, 270), "MITHILA CAFÉ", font=f_name, fill="#FFF7ED", anchor="mm")

    # Tagline
    f_tag = font("Inter.ttf", 33, "Medium")
    d.text((W // 2, 362), "Chai  ·  Chaat  ·  Thali  ·  Shakes", font=f_tag, fill="#FFE8D2", anchor="mm")

    # Pill: Begusarai
    f_pill = font("Inter.ttf", 25, "SemiBold")
    label = "B E G U S A R A I"
    tw = d.textlength(label, font=f_pill)
    pw = int(tw + 70)
    d.rounded_rectangle((W // 2 - pw // 2, 418, W // 2 + pw // 2, 478), radius=30, outline=GOLD, width=3)
    d.text((W // 2, 447), label, font=f_pill, fill=GOLD, anchor="mm")

    # QR card
    card_w, card_h = 820, 820
    card_x, card_y = (W - card_w) // 2, 610
    # drop shadow
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((card_x, card_y + 14, card_x + card_w, card_y + card_h + 14), radius=48, fill=(64, 34, 14, 46))
    from PIL import ImageFilter

    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img = Image.alpha_composite(img.convert("RGBA"), shadow).convert("RGB")
    d = ImageDraw.Draw(img)

    d.rounded_rectangle((card_x, card_y, card_x + card_w, card_y + card_h), radius=48, fill=CARD, outline=LINE, width=3)

    f_scan = font("BricolageGrotesque.ttf", 60, "Bold")
    d.text((W // 2, card_y + 74), "SCAN FOR MENU", font=f_scan, fill=INK, anchor="mm")

    qr_size = 600
    qr_resized = qr_img.convert("RGB").resize((qr_size, qr_size), Image.Resampling.NEAREST)
    qx = (W - qr_size) // 2
    qy = card_y + 128
    # finder corner accent frame
    d.rounded_rectangle((qx - 14, qy - 14, qx + qr_size + 14, qy + qr_size + 14), radius=28, fill="#FFFFFF", outline=LINE, width=3)
    img.paste(qr_resized, (qx, qy))

    f_note = font("Inter.ttf", 28, "Medium")
    d.text((W // 2, card_y + card_h - 58), "No app needed  ·  Menu updates instantly", font=f_note, fill=MUTED, anchor="mm")

    # Footer bar
    bar_y = 1442
    d.rounded_rectangle((56, bar_y, W - 56, H - 36), radius=34, fill=INK)
    f_foot_b = font("BricolageGrotesque.ttf", 34, "SemiBold")
    f_foot = font("Inter.ttf", 24, "Medium")
    d.text((W // 2, bar_y + 50), "Digital menu by ShortLoop Studio", font=f_foot_b, fill="#FFF7ED", anchor="mm")
    d.text((W // 2, bar_y + 98), "Want this for your café?  ₹499  ·  WhatsApp +91 92976 90201", font=f_foot, fill=GOLD, anchor="mm")

    # little "sample" corner tag
    f_sample = font("Inter.ttf", 20, "SemiBold")
    d.rounded_rectangle((W - 220, 24, W - 28, 66), radius=20, fill="#2A1A10")
    d.text((W - 124, 45), "SAMPLE", font=f_sample, fill=GOLD, anchor="mm")

    return img


def main() -> None:
    OUT_COPY.mkdir(parents=True, exist_ok=True)

    qr = build_qr()
    qr_img = qr.make_image(fill_color=INK, back_color="white")
    qr_path = HERE / "qr-menu.png"
    qr_img.save(qr_path)

    # Standalone SVG for print shops
    qr_svg = qrcode.image.svg.SvgFillImage
    qr2 = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_H, box_size=20, border=4, image_factory=qr_svg)
    qr2.add_data(URL)
    qr2.make(fit=True)
    svg_path = HERE / "qr-menu.svg"
    qr2.make_image(fill_color=INK, back_color="white").save(svg_path)

    standee = build_standee(qr_img)
    standee_path = HERE / "standee-mithila-cafe.png"
    standee.save(standee_path, optimize=True)

    for p in (qr_path, svg_path, standee_path):
        shutil.copy2(p, OUT_COPY / p.name)

    print("QR  :", qr_path, qr_img.size)
    print("SVG :", svg_path, svg_path.stat().st_size, "bytes")
    print("STANDEE:", standee_path, standee.size)
    print("COPIES :", OUT_COPY)


if __name__ == "__main__":
    main()
