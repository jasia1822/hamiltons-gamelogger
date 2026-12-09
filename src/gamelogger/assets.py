"""Draws the GameLogger icon (shift-light LEDs over a frame-time trace) for the .ico, tray and web app."""
from . import paths

BG_TOP, BG_BOTTOM = (36, 43, 54), (16, 20, 26)
TRACE = (74, 163, 255)
LEDS = [(47, 191, 113), (47, 191, 113), (227, 160, 8), (227, 160, 8), (229, 83, 75)]


def draw(size=1024, recording=False, simple=None):
    from PIL import Image, ImageDraw
    S = 1024
    simple = size <= 32 if simple is None else simple
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # vertical gradient background in a rounded square
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((24, 24, S - 24, S - 24), radius=230, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    # frame-time trace with one spike
    w = 92 if simple else 60
    y0 = 640 if not simple else 560
    pts = [(170, y0), (270, y0 - 22), (360, y0 + 8), (450, y0 - 14), (520, y0), (575, y0 - 290 if not simple else y0 - 330),
           (630, y0 + 6), (720, y0 - 18), (800, y0 - 4), (860, y0 - 10)]
    d.line(pts, fill=TRACE + (255,), width=w, joint="curve")
    for p in (pts[0], pts[-1]):
        d.ellipse((p[0] - w / 2, p[1] - w / 2, p[0] + w / 2, p[1] + w / 2), fill=TRACE + (255,))
    if not simple:
        r = 44
        xs = [242 + i * 135 for i in range(5)]
        for x, c in zip(xs, LEDS):
            d.ellipse((x - r - 14, 236 - r - 14, x + r + 14, 236 + r + 14), fill=c + (60,))
            d.ellipse((x - r, 236 - r, x + r, 236 + r), fill=c + (255,))
    if recording:
        d.ellipse((700, 70, 960, 330), fill=(229, 83, 75, 255), outline=(16, 20, 26, 255), width=36)
    return img.resize((size, size), Image.LANCZOS)


def build():
    paths.ASSETS.mkdir(parents=True, exist_ok=True)
    big = draw(256)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    big.save(paths.ASSETS / "gamelogger.ico", sizes=[(s, s) for s in sizes],
             append_images=[draw(s) for s in sizes])
    for s in (192, 512):
        draw(s).save(paths.ASSETS / f"icon-{s}.png")
    draw(64).save(paths.ASSETS / "tray.png")
    draw(64, recording=True).save(paths.ASSETS / "tray-rec.png")
    return paths.ASSETS / "gamelogger.ico"


if __name__ == "__main__":
    print(build())
