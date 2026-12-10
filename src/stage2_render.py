import io
import os
import random
import textwrap
import requests
from PIL import Image, ImageDraw, ImageFont

CANVAS_W, CANVAS_H = 1000, 1500

PALETTES = [
    {"card": (250, 248, 244), "text": (25, 25, 25), "accent": (186, 104, 62)},
    {"card": (255, 255, 255), "text": (30, 36, 32), "accent": (72, 118, 92)},
    {"card": (252, 246, 238), "text": (38, 28, 24), "accent": (178, 88, 65)},
    {"card": (248, 250, 252), "text": (20, 28, 42), "accent": (49, 108, 168)},
]

TEMPLATES = ["top_banner", "center_card", "bottom_card"]


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _fit_font_for_lines(draw: ImageDraw.ImageDraw, lines: list[str], start_size: int, max_width: int) -> tuple[ImageFont.FreeTypeFont, int]:
    size = start_size
    while size >= 34:
        font = _load_font(size, bold=True)
        widest = max((draw.textbbox((0, 0), line, font=font)[2] for line in lines), default=0)
        if widest <= max_width:
            return font, size
        size -= 4
    return _load_font(34, bold=True), 34


def _fetch_pexels_background(query: str) -> Image.Image:
    api_key = os.environ.get("PEXELS_API_KEY", "").strip()
    if api_key:
        try:
            resp = requests.get(
                "https://api.pexels.com/v1/search",
                headers={"Authorization": api_key},
                params={"query": query, "orientation": "portrait", "per_page": 15},
                timeout=20,
            )
            if resp.ok:
                photos = resp.json().get("photos", [])
                if photos:
                    chosen = random.choice(photos)
                    img_url = chosen["src"].get("large2x") or chosen["src"].get("portrait")
                    img_resp = requests.get(img_url, timeout=30)
                    img_resp.raise_for_status()
                    return Image.open(io.BytesIO(img_resp.content)).convert("RGB")
        except Exception as exc:
            print(f"[Stage 2] Pexels fetch warning: {exc}")

    # Zero-cost fallback: smooth warm aesthetic gradient
    img = Image.new("RGB", (CANVAS_W, CANVAS_H), (235, 228, 218))
    draw = ImageDraw.Draw(img)
    r1, g1, b1 = random.choice([(225, 214, 200), (206, 219, 212), (218, 222, 232)])
    r2, g2, b2 = (248, 245, 240)
    for y in range(CANVAS_H):
        t = y / CANVAS_H
        color = (int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t))
        draw.line([(0, y), (CANVAS_W, y)], fill=color)
    return img


def _crop_to_canvas(img: Image.Image) -> Image.Image:
    target_ratio = CANVAS_W / CANVAS_H
    w, h = img.size
    current_ratio = w / h

    if current_ratio > target_ratio:
        new_w = int(h * target_ratio)
        left = random.randint(0, max(0, w - new_w))
        img = img.crop((left, 0, left + new_w, h))
    else:
        new_h = int(w / target_ratio)
        top = random.randint(0, max(0, h - new_h))
        img = img.crop((0, top, w, top + new_h))

    # Subtle 2-6% zoom jitter guarantees a unique Fresh Pin perceptual hash
    zoom = random.uniform(1.02, 1.06)
    zw, zh = int(CANVAS_W * zoom), int(CANVAS_H * zoom)
    resized = img.resize((zw, zh), Image.Resampling.LANCZOS)
    dx = random.randint(0, zw - CANVAS_W)
    dy = random.randint(0, zh - CANVAS_H)
    return resized.crop((dx, dy, dx + CANVAS_W, dy + CANVAS_H))


def render_pin_image(
    product: dict,
    copy_data: dict,
    output_path: str,
    attempt: int = 1,
) -> tuple[str, str]:
    template_id = TEMPLATES[(attempt + random.randint(0, 2)) % len(TEMPLATES)]
    palette = random.choice(PALETTES)

    bg = _crop_to_canvas(_fetch_pexels_background(product.get("pexels_query", product["niche"])))
    canvas = bg.convert("RGBA")
    overlay = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    headline = copy_data["overlay_headline"].upper()
    subtext = copy_data["overlay_subtext"]

    wrapped_lines = textwrap.wrap(headline, width=16)[:3]
    initial_size = 62 if attempt == 1 else 52
    title_font, title_size = _fit_font_for_lines(draw, wrapped_lines, initial_size, max_width=780)
    sub_font = _load_font(30, bold=False)

    line_height = title_size + 16
    text_block_h = len(wrapped_lines) * line_height

    if template_id == "top_banner":
        draw.rectangle([0, 0, CANVAS_W, 430], fill=(*palette["card"], 244))
        draw.rectangle([0, 420, CANVAS_W, 434], fill=(*palette["accent"], 255))
        start_y = 65
        pill_y = 335
    elif template_id == "center_card":
        draw.rounded_rectangle([70, 500, CANVAS_W - 70, 1000], radius=28, fill=(*palette["card"], 244))
        draw.rounded_rectangle([90, 520, CANVAS_W - 90, 980], radius=20, outline=(*palette["accent"], 220), width=4)
        start_y = 565
        pill_y = 875
    else:
        draw.rounded_rectangle([55, 1010, CANVAS_W - 55, 1445], radius=26, fill=(*palette["card"], 246))
        draw.rectangle([55, 1010, CANVAS_W - 55, 1026], fill=(*palette["accent"], 255))
        start_y = 1070
        pill_y = 1350

    curr_y = start_y + max(0, (220 - text_block_h) // 2)
    for line in wrapped_lines:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        line_w = bbox[2] - bbox[0]
        x = (CANVAS_W - line_w) // 2
        draw.text((x, curr_y), line, font=title_font, fill=(*palette["text"], 255))
        curr_y += line_height

    # Accent CTA pill
    sub_bbox = draw.textbbox((0, 0), subtext, font=sub_font)
    sub_w = sub_bbox[2] - sub_bbox[0]
    pad_x = 34
    pill_box = [
        (CANVAS_W - sub_w) // 2 - pad_x,
        pill_y,
        (CANVAS_W + sub_w) // 2 + pad_x,
        pill_y + 56,
    ]
    draw.rounded_rectangle(pill_box, radius=28, fill=(*palette["accent"], 255))
    draw.text(((CANVAS_W - sub_w) // 2, pill_y + 10), subtext, font=sub_font, fill=(255, 255, 255, 255))

    # Visible disclosure badge
    badge_font = _load_font(22, bold=False)
    draw.rounded_rectangle([CANVAS_W - 178, 24, CANVAS_W - 24, 62], radius=12, fill=(0, 0, 0, 160))
    draw.text((CANVAS_W - 158, 30), "Ad | Affiliate", font=badge_font, fill=(255, 255, 255, 245))

    final_img = Image.alpha_composite(canvas, overlay).convert("RGB")
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    final_img.save(output_path, format="PNG", optimize=True)
    return output_path, template_id
