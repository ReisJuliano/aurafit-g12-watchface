#!/usr/bin/env python
"""Build a fully custom watch face ``.bin`` for the AuraFit G12 (JieLi JL701N, 466x466).

The output is a single ``compr=0 / fmt=5`` container (see :mod:`g12face.codec`)
that the watch renders directly once pushed into its dial cache. Everything is
drawn from scratch: background, clock, date, and the activity stats row.

Usage::

    python -m g12face.build --out out/            # procedural background
    python -m g12face.build --art my_art.png      # your own 1:1 artwork

Install on the watch (adb, watch must be paired to the phone app once):

    adb push out/g12_custom.bin \\
        /sdcard/Android/data/com.sma_aurafit/cache/dial/0.0_SF15GUC_G12_<slot>.bin

then open the face in the companion app to apply it. Keep a copy of the original
slot file first; a bad face can require re-pushing a stock one to recover.
"""
from __future__ import annotations

import argparse
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .codec import check_frame, decode_frame, pack_frame  # noqa: F401
from .container import Align, BlockInfo, BlockType, Header, WatchFaceMeta

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_PATH = os.path.join(HERE, "fonts", "RussoOne-Regular.ttf")

SCREEN = 466
SLANT = 10.0

ORANGE = (255, 101, 0, 255)      # #FF6500
WHITE = (246, 246, 246, 255)     # #F6F6F6
GRAY = (146, 146, 146, 255)      # #929292

# Localized date labels. Swap these two tuples for another language if you like.
WEEKDAYS = ("DOM", "SEG", "TER", "QUA", "QUI", "SEX", "SAB")
MONTHS = ("JAN", "FEV", "MAR", "ABR", "MAI", "JUN",
          "JUL", "AGO", "SET", "OUT", "NOV", "DEZ")

# Geometry mapping the source artwork onto the circular screen; set by load_art().
_ART: Image.Image
_CX = _CY = SCREEN / 2
_ZOOM = 1.0


# ---------------------------------------------------------------------------
# artwork -> screen geometry
# ---------------------------------------------------------------------------
def _procedural_background() -> Image.Image:
    """A brand-neutral dark radial background with an orange ring.

    Used when no artwork is supplied so the tool runs out of the box.
    """
    img = Image.new("RGBA", (SCREEN, SCREEN), (0, 0, 0, 255))
    yy, xx = np.mgrid[0:SCREEN, 0:SCREEN]
    cx = cy = SCREEN / 2
    r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (SCREEN / 2)
    shade = np.clip(1.0 - r * 0.9, 0, 1)
    arr = np.zeros((SCREEN, SCREEN, 4), dtype=np.uint8)
    arr[..., 0] = (shade * 40).astype(np.uint8)
    arr[..., 1] = (shade * 46).astype(np.uint8)
    arr[..., 2] = (shade * 60).astype(np.uint8)
    arr[..., 3] = 255
    img = Image.fromarray(arr, "RGBA")
    d = ImageDraw.Draw(img)
    d.ellipse([6, 6, SCREEN - 6, SCREEN - 6], outline=ORANGE, width=4)
    return img


def _content_bbox(im: Image.Image, thr: int = 40):
    a = np.asarray(im.convert("L")).astype(int)
    ys, xs = np.where(a > thr)
    if len(xs) == 0:
        return 0, 0, im.width - 1, im.height - 1
    return xs.min(), ys.min(), xs.max(), ys.max()


def load_art(path: str | None) -> None:
    """Load the background artwork and compute the zoom that makes its content
    fill the round screen. ``None`` uses the procedural background."""
    global _ART, _CX, _CY, _ZOOM
    if path:
        _ART = Image.open(path).convert("RGBA").resize(
            (SCREEN, SCREEN), Image.Resampling.LANCZOS
        )
    else:
        _ART = _procedural_background()
    bx0, by0, bx1, by1 = _content_bbox(_ART)
    _CX, _CY = (bx0 + bx1) / 2, (by0 + by1) / 2
    _ZOOM = SCREEN / max(bx1 - bx0, by1 - by0, 1)


def PX(x: float) -> int:
    return int(round((x - _CX) * _ZOOM + SCREEN / 2))


def PY(y: float) -> int:
    return int(round((y - _CY) * _ZOOM + SCREEN / 2))


def SZ(v: float) -> int:
    return max(1, int(round(v * _ZOOM)))


# ---------------------------------------------------------------------------
# text / sprite helpers
# ---------------------------------------------------------------------------
def _shear(img: Image.Image, deg: float) -> Image.Image:
    if not deg:
        return img
    t = np.tan(np.radians(deg))
    pad = int(round(img.height * abs(t))) + 2
    canvas = Image.new("RGBA", (img.width + pad, img.height), (0, 0, 0, 0))
    canvas.paste(img, (0, 0))
    return canvas.transform(
        canvas.size,
        Image.Transform.AFFINE,
        (1, -t, t * img.height, 0, 1, 0),
        resample=Image.Resampling.BICUBIC,
    )


def text_sprite(text, size, color, font_px, slant=SLANT, fit=0.98, ss=1):
    """Render ``text`` centered on a transparent canvas exactly ``size`` px.

    ``ss`` supersamples (render at ss x, downscale) so small fonts stay crisp.
    """
    w, h = size
    W, H = w * ss, h * ss
    font = ImageFont.truetype(FONT_PATH, font_px * ss)
    bbox = font.getbbox(text)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad = int(H * 0.45) + 2
    tmp = Image.new("RGBA", (tw + 2 * pad, th + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(tmp).text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=color)
    tmp = _shear(tmp, slant)
    bb = tmp.getbbox()
    tmp = tmp.crop(bb) if bb else tmp
    scale = min(W * fit / tmp.width, H * fit / tmp.height)
    if scale != 1.0:
        tmp = tmp.resize(
            (max(1, int(tmp.width * scale)), max(1, int(tmp.height * scale))),
            Image.Resampling.LANCZOS,
        )
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    canvas.paste(tmp, ((W - tmp.width) // 2, (H - tmp.height) // 2), tmp)
    if ss != 1:
        canvas = canvas.resize((w, h), Image.Resampling.LANCZOS)
    return canvas


def right_label(text, W, H, color, font_px, slant=SLANT, ss=3):
    """Fixed-size text right-aligned inside WxH (used for the battery strip)."""
    font = ImageFont.truetype(FONT_PATH, font_px * ss)
    bbox = font.getbbox(text)
    pad = int(H * ss * 0.6) + 2
    tmp = Image.new(
        "RGBA", (bbox[2] - bbox[0] + 2 * pad, bbox[3] - bbox[1] + 2 * pad), (0, 0, 0, 0)
    )
    ImageDraw.Draw(tmp).text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=color)
    tmp = _shear(tmp, slant)
    bb = tmp.getbbox()
    tmp = tmp.crop(bb) if bb else tmp
    canvas = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    canvas.paste(tmp, (W * ss - tmp.width - 2 * ss, (H * ss - tmp.height) // 2), tmp)
    return canvas.resize((W, H), Image.Resampling.LANCZOS)


def decimal_sprite(w, h, color=WHITE):
    k = 4
    img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = 2.3 * k
    cx, cy = w * k * 0.62, h * k - 3.0 * k
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)
    return img.resize((w, h), Image.Resampling.LANCZOS)


def nodata_sprite(w, h, color=GRAY):
    """'No reading' glyph.

    Every factory G12 face gives HeartRate 11 frames: 10 digits + this one. The
    firmware draws the 11th when the sensor has no value; with only 10 frames it
    falls back to an ugly white 'NO DATA' box. We draw a discreet dash instead.
    """
    k = 4
    img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    bw, bh = int(w * 0.55 * k), max(2, int(h * 0.10) * k)
    x0 = (w * k - bw) // 2
    y0 = int(h * k * 0.60)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=bh // 2, fill=color)
    return img.resize((w, h), Image.Resampling.LANCZOS)


# ---------------------------------------------------------------------------
# background assembly (artwork + static overlays)
# ---------------------------------------------------------------------------
def build_background() -> Image.Image:
    inv = (
        1 / _ZOOM, 0, _CX - (SCREEN / 2) / _ZOOM,
        0, 1 / _ZOOM, _CY - (SCREEN / 2) / _ZOOM,
    )
    bg = _ART.transform(
        (SCREEN, SCREEN), Image.Transform.AFFINE, inv, resample=Image.Resampling.BICUBIC
    )
    d = ImageDraw.Draw(bg)
    # slanted colon between HH and MM
    for x0, y0, x1, y1 in ((229, 170, 241, 182), (225, 192, 237, 204)):
        d.ellipse([PX(x0), PY(y0), PX(x1), PY(y1)], fill=WHITE)
    # vertical divider in the date: 11|DEZ
    d.rounded_rectangle([PX(243), PY(104), PX(245), PY(121)], radius=1, fill=WHITE)
    return bg


# ---------------------------------------------------------------------------
# all block sprites
# ---------------------------------------------------------------------------
def make_sprites():
    sprites = []

    def add(blocktype, x, y, w, h, align, imgs):
        for im in imgs:
            assert im.size == (w, h), f"{blocktype} {im.size} != {(w, h)}"
        sprites.append(dict(type=blocktype, x=x, y=y, w=w, h=h, align=align, imgs=imgs))

    def addt(blocktype, x, y, w, h, align, fn):
        W, H = SZ(w), SZ(h)
        add(blocktype, PX(x), PY(y), W, H, align, fn(W, H))

    add(BlockType.Background, 0, 0, SCREEN, SCREEN, Align.Left, [build_background()])

    addt(BlockType.WeekDay, 172, 104, 44, 18, Align.Left,
         lambda W, H: [text_sprite(t, (W, H), WHITE, 26, ss=3) for t in WEEKDAYS])
    addt(BlockType.Day, 220, 104, 10, 18, Align.Left,
         lambda W, H: [text_sprite(str(i), (W, H), WHITE, 26, ss=3) for i in range(10)])
    addt(BlockType.Month, 248, 104, 44, 18, Align.Left,
         lambda W, H: [text_sprite(t, (W, H), WHITE, 26, ss=3) for t in MONTHS])

    # clock HH:MM (24h). Fused Hours(9)/Minutes(10) blocks, as in 5 of 6 factory
    # faces -- halves the digit-frame count.
    for btype, x, color in ((BlockType.Hours, 70, WHITE), (BlockType.Minutes, 252, ORANGE)):
        addt(btype, x, 136, 72, 104, Align.Left,
             lambda W, H, c=color: [text_sprite(str(i), (W, H), c, 150, ss=2) for i in range(10)])

    def small(ch, size, c=WHITE):
        return text_sprite(ch, size, c, 30, ss=4)

    addt(BlockType.HeartRate, 101, 277, 19, 26, Align.Center,
         lambda W, H: [small(str(i), (W, H)) for i in range(10)] + [nodata_sprite(W, H)])
    addt(BlockType.Calories, 188, 277, 19, 26, Align.Center,
         lambda W, H: [small(str(i), (W, H)) for i in range(10)])
    addt(BlockType.Distance, 277, 277, 19, 26, Align.Center,
         lambda W, H: [small(str(i), (W, H)) for i in range(10)] + [decimal_sprite(W, H)])

    # Battery: Battery(38) is absent from every stock G12 face and renders the
    # white 'NO DATA' box here. BatteryStrip always appears with 6 frames in the
    # stocks, so we use the same six levels shown as an approximate number. The
    # value still comes from the watch; it just loses granularity (steps of 20).
    addt(BlockType.BatteryStrip, 324, 277, 66, 26, Align.Left,
         lambda W, H: [right_label(str(v), W, H, WHITE, 30, ss=4)
                       for v in (0, 20, 40, 60, 80, 100)])
    return sprites


# ---------------------------------------------------------------------------
# preview (same alignment semantics the watch uses)
# ---------------------------------------------------------------------------
def render_preview(sprites, hour=23, minutes=47, week_day=5, day=11,
                   month=12, hr=106, kcal=2345, dist=22.5, batt=87):
    img = Image.new("RGBA", (SCREEN, SCREEN), (0, 0, 0, 255))
    by = {b["type"]: b for b in sprites}

    def paint(im, x, y):
        img.paste(im, (int(x), int(y)), im)

    def number(b, value, digits, pad=True):
        s = str(value).zfill(digits) if pad else str(value)
        seq = [10 if ch == "." else int(ch) for ch in s]
        x0, w, y = b["x"], b["w"], b["y"]
        if b["align"] == Align.Right:
            for i, g in enumerate(seq):
                paint(b["imgs"][g], x0 - (len(seq) - i) * w, y)
        elif b["align"] == Align.Center:
            start = x0 - (len(seq) * w) // 2
            for i, g in enumerate(seq):
                paint(b["imgs"][g], start + i * w, y)
        else:
            for i, g in enumerate(seq):
                paint(b["imgs"][g], x0 + i * w, y)

    paint(by[BlockType.Background]["imgs"][0], 0, 0)
    wd = by[BlockType.WeekDay]
    paint(wd["imgs"][week_day], wd["x"], wd["y"])
    number(by[BlockType.Day], day, 2)
    mo = by[BlockType.Month]
    paint(mo["imgs"][month - 1], mo["x"], mo["y"])
    number(by[BlockType.Hours], hour, 2)
    number(by[BlockType.Minutes], minutes, 2)
    number(by[BlockType.HeartRate], hr, 0, False)
    number(by[BlockType.Calories], kcal, 0, False)
    number(by[BlockType.Distance], dist, 0, False)
    bs = by[BlockType.BatteryStrip]
    n = len(bs["imgs"])
    idx = min(n - 1, max(0, int(round(batt * (n - 1) / 100))))
    paint(bs["imgs"][idx], bs["x"], bs["y"])
    return img


# ---------------------------------------------------------------------------
# container assembly
# ---------------------------------------------------------------------------
def build():
    sprites = make_sprites()
    preview = render_preview(sprites)

    entries = [dict(type=BlockType.Preview, x=0, y=0, w=160, h=160, align=Align.Left,
                    imgs=[preview.resize((160, 160), Image.Resampling.LANCZOS)])]
    entries += sprites

    frames, sizes, infos = [], [], []
    for e in entries:
        img_id = len(frames)
        for im in e["imgs"]:
            f = pack_frame(im)
            check_frame(f, e["w"], e["h"])
            frames.append(f)
            sizes.append(len(f))
        infos.append(dict(type=e["type"], img_id=img_id, n=len(e["imgs"]),
                          w=e["w"], h=e["h"], x=e["x"], y=e["y"], align=e["align"]))

    npl, nblocks = len(frames), len(infos)
    img_start = Header.size + nblocks * BlockInfo.size + npl * 4
    offs = [img_start]
    for s in sizes[:-1]:
        offs.append(offs[-1] + s)

    blocks = [
        BlockInfo(img_offset=offs[b["img_id"]], img_id=b["img_id"], width=b["w"],
                  height=b["h"], pos_x=b["x"], pos_y=b["y"], num_imgs=b["n"],
                  blocktype=b["type"], align=b["align"], compr=0, is_rgba=True)
        for b in infos
    ]
    meta = WatchFaceMeta(Header(npl, nblocks, 2), blocks, sizes)
    data = bytes(meta) + b"".join(frames)

    # validate: re-parse and round-trip every frame
    md = WatchFaceMeta.loads(data)
    assert md.header.num_blocks == nblocks
    assert md.header.num_img_info == npl
    off = 0
    for bi in md.blocks:
        off = bi.img_offset
        for k in range(bi.num_imgs):
            sz = md.img_sizes[bi.img_id + k]
            check_frame(data[off : off + sz], bi.width, bi.height)
            off += sz
    assert off <= len(data)
    return data, entries, preview


def main(argv=None):
    p = argparse.ArgumentParser(description="Build a custom AuraFit G12 watch face .bin")
    p.add_argument("--out", default="out", help="output directory (default: out)")
    p.add_argument("--art", default=None,
                   help="square background artwork (PNG/JPG); omitted = procedural")
    p.add_argument("--sprites", action="store_true", help="also dump every sprite as PNG")
    args = p.parse_args(argv)

    load_art(args.art)
    os.makedirs(args.out, exist_ok=True)
    data, entries, preview = build()

    bin_path = os.path.join(args.out, "g12_custom.bin")
    with open(bin_path, "wb") as f:
        f.write(data)
    preview.save(os.path.join(args.out, "preview.png"))

    if args.sprites:
        sprite_dir = os.path.join(args.out, "sprites")
        os.makedirs(sprite_dir, exist_ok=True)
        for e in entries:
            for k, im in enumerate(e["imgs"]):
                im.save(os.path.join(sprite_dir, f"{e['type'].name}_{k:02d}.png"))

    n_frames = sum(len(e["imgs"]) for e in entries)
    print(f"bin     : {bin_path}  ({len(data):,} bytes)")
    print(f"blocks  : {len(entries)} | frames: {n_frames}")
    print(f"preview : {os.path.join(args.out, 'preview.png')}")


if __name__ == "__main__":
    main()
