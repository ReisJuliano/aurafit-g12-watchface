# aurafit-g12

Generate fully custom watch faces for the **AuraFit G12** fitness watch
(SMA companion app, **JieLi JL701N** MCU, 466×466 round AMOLED) — and the
reverse-engineering notes that made it possible.

<p align="center">
  <img src="examples/preview.png" width="300" alt="Generated watch face preview">
</p>

The watch's companion app only ships a fixed catalogue of faces and a limited
editor. This project builds a complete face — background, 24h clock, date,
and an activity row (heart rate, calories, distance, battery) — as a single
`.bin` the firmware renders directly. No app, no cloud, no account.

> **Status:** works on real hardware. The default build is byte-for-byte the
> one validated on-device. Everything here was learned by observation; it is
> research/interoperability work, not affiliated with or endorsed by the
> vendor.

## Quick start

```bash
pip install -r requirements.txt

# procedural background (runs out of the box)
python -m g12face.build --out out/

# or bring your own square artwork
python -m g12face.build --art my_art.png --out out/
```

This writes `out/g12_custom.bin` and `out/preview.png`.

### Install on the watch

The watch must have been paired once with the official companion app. Then,
over adb (the phone side, not the watch directly):

```bash
# back up the slot first — this is your recovery copy
adb pull /sdcard/Android/data/com.sma_aurafit/cache/dial/0.0_SF15GUC_G12_<slot>.bin  backup.bin

adb push out/g12_custom.bin \
    /sdcard/Android/data/com.sma_aurafit/cache/dial/0.0_SF15GUC_G12_<slot>.bin
```

Open the custom face in the app to apply it. If a face misbehaves, push the
backup back to the same path and re-select it.

> **Warning — use at your own risk.** A malformed face can make the watch
> reboot-loop while that slot is selected. Recovery is re-pushing a known-good
> `.bin` to the same slot (and, worst case, a factory reset). Always keep the
> backup from the `adb pull` above.

## How it works

A `.bin` face is a small container followed by raw image frames:

```
Header            <HBB>  = (num_frames, num_blocks, 2)
BlockInfo[]       num_blocks × 20 bytes   (one per on-screen element)
img_size_info[]   num_frames × u32        (byte size of each frame)
frames            concatenated frame bytes
```

Each **block** is one element — background, the hours font (10 digit frames),
the battery strip, and so on. The firmware picks the frame to show from the
live value (e.g. digit `7`, or battery level bucket).

Each **frame** uses the only encoding the G12 firmware renders from a
user-pushed face — uncompressed `compr=0 / fmt=5`:

```
header (4 bytes): [5][(W*4)&0xFF][((H%8)<<5)|((W*4)>>8)][H//8]
body            : per pixel  RGB565 little-endian (2 B) + alpha (1 B)
```

Three findings keep a generated face from crashing the watch, all the hard way:

- **Only `compr=0 / fmt=5` is safe.** The vendor's own per-row RLE (`compr=4`)
  and the proprietary 4-line strip codec (`compr=8`) either have no off-device
  encoder or crash the watch at 99 % of the transfer.
- **Byte order is little-endian**, pinned by decoding a factory pointer sprite
  both ways — one reading is the watch's orange, the other is magenta.
- **Stay inside the firmware's frame-count envelope.** No factory block exceeds
  12 frames; a numeric block with the wrong frame count falls back to a white
  "NO DATA" box. HeartRate needs 11 frames (10 digits + a "no reading" glyph).

The full account — tools, dead ends, and the on-device experiments — is in
[`docs/REVERSE-ENGINEERING.md`](docs/REVERSE-ENGINEERING.md).

## Layout

```
g12face/
  container.py   container format: Header, BlockInfo, WatchFaceMeta (clean-room)
  codec.py       the G12 frame codec: pack / decode / validate
  build.py       the generator + CLI
  fonts/         bundled display font (Russo One, SIL OFL)
docs/
  REVERSE-ENGINEERING.md
examples/
  preview.png
```

The container module is a clean-room re-implementation written from the
observed byte layout. The excellent [`BojanSof/sma-wf-editor`](https://github.com/BojanSof/sma-wf-editor)
was a reference for the *general* SMA family; the G12's pixel packing differs
(byte order, alpha position, no row padding) and is implemented here from
scratch.

## Customizing

- **Background:** `--art path.png` (square; its content is auto-zoomed to fill
  the round screen). Without it you get a neutral procedural background.
- **Language:** edit `WEEKDAYS` / `MONTHS` in `g12face/build.py`.
- **Colors / positions:** the constants at the top of `build.py`
  (`ORANGE`, `WHITE`, element coordinates in `make_sprites`).

## License

[MIT](LICENSE). Bundled font Russo One is under the SIL Open Font License 1.1
(`g12face/fonts/OFL.txt`).
