"""Génère l'icône (.ico) et les images de l'installateur aux couleurs Windy.
Utilise assets/logo.png s'il existe, sinon un monogramme « Z »."""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A = os.path.join(ROOT, "assets")
VIOLET, CREAM, LILAS, INK = (117, 102, 194), (253, 248, 242), (217, 206, 242), (47, 41, 68)
FONT = os.path.join(A, "fonts", "Fraunces-SemiBold.ttf")
LOGO = os.path.join(A, "logo.png")


def mark(size):
    """Logo carré : ton PNG si présent, sinon « Z » crème sur violet arrondi."""
    if os.path.exists(LOGO):
        logo = Image.open(LOGO).convert("RGBA")
        logo.thumbnail((size, size), Image.LANCZOS)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(logo, ((size - logo.width) // 2, (size - logo.height) // 2), logo)
        return out
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 4, fill=VIOLET)
    f = ImageFont.truetype(FONT, int(size * 0.66))
    d.text((size / 2, size / 2 + size * 0.02), "Z", font=f, fill=CREAM, anchor="mm")
    return im


def main():
    big = mark(256)
    big.save(os.path.join(A, "zephyr.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(os.path.join(A, "zephyr.png"))
    # image latérale de l'assistant d'installation (Inno Setup, 100 % et 200 %)
    for scale, suffix in ((1, ""), (2, "@2x")):
        w, h = 164 * scale, 314 * scale
        im = Image.new("RGB", (w, h), VIOLET)
        d = ImageDraw.Draw(im)
        for i in range(h):  # léger dégradé vers le lilas
            t = i / h
            d.line([(0, i), (w, i)], fill=tuple(int(VIOLET[k] + (LILAS[k] - VIOLET[k]) * t * 0.35) for k in range(3)))
        m = mark(int(84 * scale))
        if os.path.exists(LOGO):  # logo sur une pastille crème pour rester lisible
            pad = Image.new("RGBA", (m.width + 24 * scale, m.height + 24 * scale), (0, 0, 0, 0))
            ImageDraw.Draw(pad).rounded_rectangle((0, 0, pad.width - 1, pad.height - 1), radius=22 * scale, fill=CREAM)
            pad.paste(m, (12 * scale, 12 * scale), m)
            m = pad
        im.paste(m, ((w - m.width) // 2, int(70 * scale)), m)
        f = ImageFont.truetype(FONT, int(30 * scale))
        d.text((w / 2, 215 * scale), "Zéphyr", font=f, fill=CREAM, anchor="mm")
        f2 = ImageFont.truetype(os.path.join(A, "fonts", "WorkSans-Regular.ttf"), int(11 * scale))
        d.text((w / 2, 245 * scale), "by Windy Project", font=f2, fill=LILAS, anchor="mm")
        im.save(os.path.join(A, f"wizard{suffix}.bmp"))
        small = Image.new("RGB", (55 * scale, 55 * scale), CREAM)
        sm = mark(int(47 * scale))
        small.paste(sm, (4 * scale, 4 * scale), sm)
        small.save(os.path.join(A, f"wizard_small{suffix}.bmp"))
    print("assets OK", "(logo perso)" if os.path.exists(LOGO) else "(monogramme Z)")


if __name__ == "__main__":
    main()
