#!/usr/bin/env python3
"""Generate Tuneget+ Android launcher icons and splash screens.

The PNG assets are generated (not committed) so the repository stays
text-only; CI runs this before building the APK. The drawing matches
www/icon.svg exactly: graphite rounded square, amber ring and arrow,
cream play triangle.

Requires Pillow:  pip install pillow
"""
import os

from PIL import Image, ImageDraw

GRAPHITE = (19, 20, 23, 255)      # #131417
AMBER = (232, 163, 61, 255)       # #e8a33d
CREAM = (242, 240, 234, 255)      # #f2f0ea
SS = 4                            # supersampling factor

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "..", "android", "app", "src", "main", "res")


def draw_glyph(d, s):
    """Draw ring + play + arrow in a 512x512 design space scaled by s.

    Geometry measured from the canonical Tuneget icon (option 1,
    graphite + amber): full amber ring, cream play triangle, and a
    download arrow merged into the bottom of the ring.
    """
    # Amber ring: centre (256, 256), outer radius 176, stroke 34.
    r = 159
    box = [(256 - r) * s, (256 - r) * s, (256 + r) * s, (256 + r) * s]
    d.ellipse(box, outline=AMBER, width=int(34 * s))
    # Cream play triangle.
    d.polygon([(205 * s, 178 * s), (345 * s, 256 * s), (205 * s, 334 * s)],
              fill=CREAM)
    # Amber download arrow merged into the ring bottom.
    d.polygon([(212 * s, 408 * s), (300 * s, 408 * s), (256 * s, 448 * s)],
              fill=AMBER)
    d.rectangle([234 * s, 360 * s, 278 * s, 428 * s], fill=AMBER)


def icon(size, shape):
    """shape: 'square' (rounded), 'round' (circle), 'foreground' (glyph only)."""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = big / 512
    if shape == "square":
        d.rounded_rectangle([0, 0, big - 1, big - 1], radius=104 * s,
                            fill=GRAPHITE)
        draw_glyph(d, s)
    elif shape == "round":
        d.ellipse([0, 0, big - 1, big - 1], fill=GRAPHITE)
        glyph = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        draw_glyph(ImageDraw.Draw(glyph), s)
        inner = int(big * 0.86)
        glyph = glyph.resize((inner, inner), Image.LANCZOS)
        img.paste(glyph, ((big - inner) // 2, (big - inner) // 2), glyph)
    else:  # adaptive-icon foreground: glyph inside the safe zone
        glyph = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        draw_glyph(ImageDraw.Draw(glyph), s)
        inner = int(big * 0.66)
        glyph = glyph.resize((inner, inner), Image.LANCZOS)
        img.paste(glyph, ((big - inner) // 2, (big - inner) // 2), glyph)
    return img.resize((size, size), Image.LANCZOS)


def splash(width, height):
    img = Image.new("RGB", (width, height), GRAPHITE[:3])
    side = int(min(width, height) * 0.42)
    badge = icon(side, "square")
    img.paste(badge, ((width - side) // 2, (height - side) // 2), badge)
    return img


def save(img, *parts):
    path = os.path.join(RES, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path)
    print("wrote", os.path.relpath(path))


def main():
    densities = {"mdpi": 48, "hdpi": 72, "xhdpi": 96,
                 "xxhdpi": 144, "xxxhdpi": 192}
    for name, size in densities.items():
        save(icon(size, "square"), f"mipmap-{name}", "ic_launcher.png")
        save(icon(size, "round"), f"mipmap-{name}", "ic_launcher_round.png")
        save(icon(size, "foreground"), f"mipmap-{name}",
             "ic_launcher_foreground.png")
    splashes = {
        "drawable": (480, 320),
        "drawable-land-mdpi": (480, 320),
        "drawable-land-hdpi": (800, 480),
        "drawable-land-xhdpi": (1280, 720),
        "drawable-land-xxhdpi": (1600, 960),
        "drawable-land-xxxhdpi": (1920, 1280),
        "drawable-port-mdpi": (320, 480),
        "drawable-port-hdpi": (480, 800),
        "drawable-port-xhdpi": (720, 1280),
        "drawable-port-xxhdpi": (960, 1600),
        "drawable-port-xxxhdpi": (1280, 1920),
    }
    for folder, (w, h) in splashes.items():
        save(splash(w, h), folder, "splash.png")


if __name__ == "__main__":
    main()
