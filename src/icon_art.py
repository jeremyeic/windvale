"""Windvale app icon: an original floating island (cottage, round tree, sandy path, soil and hanging roots)
in a storybook sky with a big soft cumulus. Pillow only. draw_icon(size) -> RGB square image.

The subject stays inside the central circle of radius 0.4 * size, so maskable cropping is safe.
Everything is drawn on a 1024 design grid, supersampled, then downscaled."""
import math, random
from PIL import Image, ImageDraw, ImageFilter, ImageChops

D = 1024  # design grid


def _lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def _layer(W, rgb=(255, 255, 255)):
    # transparent pixels carry the layer's own colour, so blurring leaves no dark fringe
    return Image.new('RGBA', (W, W), tuple(rgb) + (0,))


def _sky(W, k):
    top, mid, low = (46, 124, 202), (98, 170, 228), (198, 230, 244)
    col = Image.new('RGB', (1, W))
    for y in range(W):
        t = y / (W - 1)
        c = _lerp(top, mid, t / .55) if t < .55 else _lerp(mid, low, (t - .55) / .45)
        col.putpixel((0, y), c)
    sky = col.resize((W, W)).convert('RGBA')
    # warm glow from the upper left
    glow = _layer(W, (214, 238, 255)); g = ImageDraw.Draw(glow)
    g.ellipse([(-200) * k, (-260) * k, 420 * k, 360 * k], fill=(214, 238, 255, 95))
    sky = Image.alpha_composite(sky, glow.filter(ImageFilter.GaussianBlur(170 * k)))
    return sky


def _cloud(W, k, puffs, shade=(196, 214, 236), lift=26, blur=3.0, alpha=255):
    """A cumulus: shaded puffs, then white puffs nudged up and left, then a soft blur."""
    lay = _layer(W, (236, 242, 250)); d = ImageDraw.Draw(lay)
    for (x, y, r) in puffs:
        d.ellipse([(x - r * .96) * k, (y - r * .8) * k, (x + r * .96) * k, (y + r * .96) * k], fill=shade + (alpha,))
    for (x, y, r) in puffs:   # white puffs lifted up: the grey only shows along the bottoms
        d.ellipse([(x - r - 4) * k, (y - r - lift) * k, (x + r - 4) * k, (y + r - lift) * k], fill=(255, 255, 255, alpha))
    for (x, y, r) in puffs:   # bright sunlit caps
        rr = r * .55
        d.ellipse([(x - rr - 18) * k, (y - rr - lift - r * .35) * k, (x + rr - 18) * k, (y + rr - lift - r * .35) * k], fill=(255, 253, 246, alpha))
    return lay.filter(ImageFilter.GaussianBlur(blur * k))


def _poly(d, pts, k, fill):
    d.polygon([(x * k, y * k) for x, y in pts], fill=fill)


def _curve(p0, p1, p2, n=24):
    return [((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0], (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]) for t in [i / n for i in range(n + 1)]]


def draw_icon(size):
    W = max(1024, size * 2)
    k = W / D
    rnd = random.Random(7)
    img = _sky(W, k)
    # the big cumulus behind the island, a small one lower left, a wisp at the top
    big = [(560, 330, 120), (690, 300, 130), (800, 360, 100), (440, 380, 90), (630, 410, 110), (760, 430, 90), (360, 430, 70), (880, 430, 70), (520, 450, 80)]
    img = Image.alpha_composite(img, _cloud(W, k, big))
    img = Image.alpha_composite(img, _cloud(W, k, [(170, 640, 50), (230, 620, 62), (290, 650, 44), (130, 665, 34)], lift=16, alpha=235))
    img = Image.alpha_composite(img, _cloud(W, k, [(250, 190, 26), (290, 180, 34), (330, 192, 24)], lift=10, blur=4, alpha=200))

    cx, top = 512, 548          # island centre and top surface height
    rx, ry = 300, 92
    # ---- underside: earth and rock tapering to a point
    under = _layer(W, (118, 82, 52)); d = ImageDraw.Draw(under)
    rim = [(cx + rx * math.cos(a), top + ry * .55 * math.sin(a)) for a in [math.pi * i / 40 for i in range(0, 41)]]  # front half of rim (left to right through the bottom)
    rim = sorted(rim, key=lambda p: p[0])
    body = [(cx - rx, top)] + _curve((cx - rx, top), (cx - 250, top + 210), (cx - 40, top + 330))[1:] + [(cx + 6, top + 345)] + _curve((cx + 50, top + 320), (cx + 260, top + 200), (cx + rx, top))
    _poly(d, body, k, (128, 88, 54, 255))
    # darker right side and lower core
    right = [(cx + 10, top + 40)] + _curve((cx + 10, top + 40), (cx + 120, top + 160), (cx + 6, top + 345)) + _curve((cx + 50, top + 320), (cx + 260, top + 200), (cx + rx, top))[::-1]
    _poly(d, right, k, (96, 64, 42, 255))
    _poly(d, [(cx - 200, top + 120), (cx - 60, top + 150), (cx + 120, top + 130), (cx + 40, top + 300), (cx - 30, top + 320), (cx - 150, top + 220)], k, (110, 76, 48, 255))
    # rocky strata
    for (y0, a0, col) in [(top + 70, 1.0, (160, 118, 78)), (top + 140, .82, (150, 108, 70)), (top + 210, .6, (138, 98, 64))]:
        pts = [(cx - rx * a0 * .95 + i * (rx * a0 * 1.9) / 30, y0 + 10 * math.sin(i * .9) + 6 * rnd.random()) for i in range(31)]
        d.line([(x * k, y * k) for x, y in pts], fill=col + (200,), width=int(4 * k))
    for _ in range(26):   # pebbles in the earth
        x = cx + (rnd.random() - .5) * rx * 1.4; y = top + 40 + rnd.random() * 200
        if abs(x - cx) < rx * (1 - (y - top) / 360) * .9:
            r = 5 + rnd.random() * 9
            d.ellipse([(x - r) * k, (y - r * .7) * k, (x + r) * k, (y + r * .7) * k], fill=(170, 140, 108, 255))
    under = under.filter(ImageFilter.GaussianBlur(1.2 * k))
    img = Image.alpha_composite(img, under)
    # hanging roots and mossy vines
    roots = _layer(W, (98, 70, 46)); d = ImageDraw.Draw(roots)
    for i in range(12):
        x0 = cx - 230 + i * 42 + rnd.random() * 14
        depth = 1 - abs(x0 - cx) / rx
        y0 = top + 60 + depth * 200
        L = 60 + rnd.random() * 90
        pts = _curve((x0, y0), (x0 + (rnd.random() - .5) * 60, y0 + L * .6), (x0 + (rnd.random() - .5) * 40, y0 + L))
        d.line([(x * k, y * k) for x, y in pts], fill=(98, 70, 46, 255), width=max(2, int((3 + rnd.random() * 3) * k)))
    for i in range(7):
        x0 = cx - 270 + i * 90 + rnd.random() * 20
        L = 50 + rnd.random() * 70
        pts = _curve((x0, top + 18), (x0 + 14, top + 18 + L * .5), (x0 - 6, top + 18 + L))
        d.line([(x * k, y * k) for x, y in pts], fill=(62, 124, 49, 255), width=int(5 * k))
        for j in range(3, len(pts), 6):
            x, y = pts[j]
            d.ellipse([(x - 8) * k, (y - 5) * k, (x + 8) * k, (y + 5) * k], fill=(116, 178, 74, 255))
    img = Image.alpha_composite(img, roots)
    # little floating rocks
    rocks = _layer(W, (118, 82, 52)); d = ImageDraw.Draw(rocks)
    for (x, y, s) in [(332, 800, 28), (704, 786, 20)]:
        _poly(d, [(x - s, y - s * .3), (x + s, y - s * .35), (x + s * .5, y + s * .8), (x - s * .2, y + s)], k, (118, 82, 52, 255))
        d.ellipse([(x - s * 1.05) * k, (y - s * .55) * k, (x + s * 1.05) * k, (y - s * .05) * k], fill=(102, 162, 64, 255))
    img = Image.alpha_composite(img, rocks.filter(ImageFilter.GaussianBlur(.8 * k)))
    # a thin waterfall from the right rim
    fall = _layer(W, (232, 248, 255)); d = ImageDraw.Draw(fall)
    for i, (w, a) in enumerate([(26, 120), (16, 200), (7, 255)]):
        pts = _curve((cx + 228, top + 40), (cx + 246, top + 90), (cx + 250, top + 250))
        d.line([(x * k, y * k) for x, y in pts], fill=(232, 248, 255, a), width=int(w * k))
    fade = Image.new('L', (W, W), 0); fd = ImageDraw.Draw(fade)
    for y in range(int((top + 30) * k), int((top + 260) * k)):
        t = (y / k - top - 30) / 230
        fd.line([(0, y), (W, y)], fill=int(255 * max(0, 1 - t ** 1.6)))
    fall.putalpha(ImageChops.multiply(fall.getchannel('A'), fade))
    img = Image.alpha_composite(img, fall.filter(ImageFilter.GaussianBlur(1.5 * k)))
    # ---- the grassy top
    topl = _layer(W, (96, 156, 60)); d = ImageDraw.Draw(topl)
    d.ellipse([(cx - rx - 6) * k, (top - ry + 14) * k, (cx + rx + 6) * k, (top + ry + 24) * k], fill=(62, 120, 46, 255))      # shaded lip
    d.ellipse([(cx - rx) * k, (top - ry) * k, (cx + rx) * k, (top + ry) * k], fill=(102, 164, 62, 255))
    d.ellipse([(cx - rx + 30) * k, (top - ry + 6) * k, (cx + rx - 60) * k, (top + ry - 34) * k], fill=(132, 188, 84, 255))
    d.ellipse([(cx - rx + 70) * k, (top - ry + 12) * k, (cx + 40) * k, (top + 10) * k], fill=(160, 206, 104, 255))
    for i in range(22):   # grass tufts hanging over the lip
        a = math.pi * (i + .5) / 22
        x = cx - rx * math.cos(a); y = top + ry * math.sin(a) + 12
        d.ellipse([(x - 16) * k, (y - 10) * k, (x + 16) * k, (y + 12) * k], fill=(78, 140, 52, 255))
    topl = topl.filter(ImageFilter.GaussianBlur(1.5 * k))
    img = Image.alpha_composite(img, topl)
    det = _layer(W, (120, 170, 80)); d = ImageDraw.Draw(det)
    # sandy path from the cottage door to the front rim
    path = _curve((452, 560), (420, 600), (500, 640)) + [(560, 646)] + _curve((560, 646), (470, 600), (488, 560))[1:]
    _poly(d, path, k, (190, 152, 98, 255))
    path2 = _curve((458, 560), (430, 600), (505, 636)) + [(548, 640)] + _curve((548, 640), (474, 600), (482, 560))[1:]
    _poly(d, path2, k, (232, 204, 150, 255))
    # flowers
    for _ in range(46):
        a = rnd.random() * math.pi * 2; rr = math.sqrt(rnd.random()) * .92
        x = cx + math.cos(a) * rx * rr; y = top + math.sin(a) * ry * rr * .9
        if 400 < x < 600 and y < 600: continue
        c = rnd.choice([(255, 255, 255), (255, 241, 168), (255, 192, 207), (246, 166, 208), (201, 182, 255)])
        r = 4 + rnd.random() * 3
        d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=c + (255,))
    # ---- the round tree (behind the cottage on the right)
    tx, ty = 642, 548
    d.ellipse([(tx - 70) * k, (ty - 12) * k, (tx + 90) * k, (ty + 22) * k], fill=(50, 98, 40, 150))
    _poly(d, [(tx - 12, ty), (tx - 7, ty - 80), (tx + 7, ty - 80), (tx + 13, ty)], k, (122, 85, 54, 255))
    _poly(d, [(tx + 1, ty), (tx + 1, ty - 80), (tx + 7, ty - 80), (tx + 13, ty)], k, (92, 63, 39, 255))
    for (ox, oy, r, c) in [(10, -140, 92, (47, 106, 43)), (-46, -150, 58, (78, 143, 55)), (52, -150, 60, (78, 143, 55)), (0, -196, 62, (95, 162, 63)),
                           (-30, -176, 50, (116, 178, 74)), (-38, -196, 30, (134, 190, 85)), (-48, -206, 14, (191, 224, 138))]:
        d.ellipse([(tx + ox - r) * k, (ty + oy - r) * k, (tx + ox + r) * k, (ty + oy + r) * k], fill=c + (255,))
    for _ in range(9):
        x = tx + (rnd.random() - .6) * 120; y = ty - 150 + (rnd.random() - .6) * 110
        d.ellipse([(x - 5) * k, (y - 5) * k, (x + 5) * k, (y + 5) * k], fill=(232, 245, 190, 150))
    # ---- the cottage
    hx, hy = 420, 562     # bottom-left of the front wall
    hw, hh = 120, 74
    d.ellipse([(hx - 10) * k, (hy - 14) * k, (hx + hw + 70) * k, (hy + 14) * k], fill=(46, 92, 36, 140))
    _poly(d, [(hx + hw, hy), (hx + hw + 46, hy - 22), (hx + hw + 46, hy - hh - 20), (hx + hw, hy - hh)], k, (226, 210, 180, 255))      # side wall
    _poly(d, [(hx, hy), (hx + hw, hy), (hx + hw, hy - hh), (hx, hy - hh)], k, (250, 241, 222, 255))                                        # front wall
    _poly(d, [(hx + hw, hy - hh - 2), (hx + hw + 46, hy - hh - 22), (hx + hw / 2 + 46, hy - hh - 104), (hx + hw / 2, hy - hh - 84)], k, (158, 60, 42, 255))   # roof side
    _poly(d, [(hx - 16, hy - hh + 6), (hx + hw + 16, hy - hh + 6), (hx + hw / 2, hy - hh - 86)], k, (201, 85, 59, 255))                    # roof front gable
    _poly(d, [(hx + hw / 2, hy - hh - 86), (hx + hw + 16, hy - hh + 6), (hx + hw + 4, hy - hh + 6), (hx + hw / 2, hy - hh - 70)], k, (170, 66, 46, 255))
    for i in range(1, 4):
        y = hy - hh + 6 - i * 22
        half = (hw / 2 + 16) * (1 - i * 22 / 92)
        d.line([((hx + hw / 2 - half) * k, y * k), ((hx + hw / 2 + half) * k, y * k)], fill=(176, 70, 48, 255), width=int(3 * k))
    d.ellipse([(hx + hw / 2 - 12) * k, (hy - hh - 52) * k, (hx + hw / 2 + 12) * k, (hy - hh - 28) * k], fill=(242, 193, 78, 255))           # round attic window
    d.ellipse([(hx + hw / 2 - 12) * k, (hy - hh - 52) * k, (hx + hw / 2 + 12) * k, (hy - hh - 28) * k], outline=(122, 85, 54, 255), width=int(3 * k))
    _poly(d, [(hx + hw / 2 - 13, hy), (hx + hw / 2 + 13, hy), (hx + hw / 2 + 13, hy - 42), (hx + hw / 2 - 13, hy - 42)], k, (122, 85, 54, 255))   # door
    d.ellipse([(hx + hw / 2 - 13) * k, (hy - 55) * k, (hx + hw / 2 + 13) * k, (hy - 29) * k], fill=(122, 85, 54, 255))
    for wx in (hx + 14, hx + hw - 36):
        d.rectangle([wx * k, (hy - 52) * k, (wx + 22) * k, (hy - 30) * k], fill=(242, 193, 78, 255), outline=(122, 85, 54, 255), width=int(3 * k))
        d.line([((wx + 11) * k, (hy - 52) * k), ((wx + 11) * k, (hy - 30) * k)], fill=(122, 85, 54, 255), width=int(2 * k))
    # chimney and smoke
    d.rectangle([(hx + hw - 8) * k, (hy - hh - 70) * k, (hx + hw + 12) * k, (hy - hh - 28) * k], fill=(216, 204, 181, 255))
    d.rectangle([(hx + hw - 11) * k, (hy - hh - 76) * k, (hx + hw + 15) * k, (hy - hh - 68) * k], fill=(181, 166, 142, 255))
    img = Image.alpha_composite(img, det)
    smoke = _layer(W, (255, 255, 255)); d = ImageDraw.Draw(smoke)
    for i, (ox, oy, r) in enumerate([(4, -96, 13), (-6, -124, 17), (8, -156, 21), (-4, -192, 25)]):
        x = hx + hw + ox; y = hy - hh + oy
        d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=(255, 255, 255, 190 - i * 38))
    img = Image.alpha_composite(img, smoke.filter(ImageFilter.GaussianBlur(7 * k)))
    # birds
    b = ImageDraw.Draw(img)
    for (x, y, s) in [(300, 300, 14), (336, 280, 10)]:
        b.line([((x - s) * k, (y - s * .4) * k), (x * k, y * k), ((x + s) * k, (y - s * .4) * k)], fill=(70, 96, 120, 255), width=max(2, int(3 * k)), joint='curve')
    # gentle paper warmth
    warm = Image.new('RGBA', (W, W), (255, 236, 200, 18))
    img = Image.alpha_composite(img, warm)
    return img.convert('RGB').resize((size, size), Image.LANCZOS)


if __name__ == '__main__':
    import sys
    for s in (int(a) for a in (sys.argv[1:] or ['512'])):
        draw_icon(s).save('icon-%d.png' % s)
