# Reverse-engineering the AuraFit G12 watch-face format

How the format in this repo was recovered — the tools, the findings, and the
dead ends — on a watch with no public SDK and a server-side face compiler.

> This documents **method and observations only**. It redistributes none of the
> vendor's binaries (app, native libraries, firmware) and none of their face
> assets. Reproducing it requires your own device and your own copy of the app.

## Target

- **Watch:** AuraFit G12 — JieLi **JL701N** MCU, 466×466 round AMOLED.
- **Companion app:** an SMA/`smable3`-based Android app.
- **Goal:** produce a custom-face `.bin` the watch renders, without the app's
  editor or its cloud compiler.

## Toolbox

- **Android emulator** running the companion app, rooted, so native code and
  file I/O could be observed. The app's ARM64 native libraries run under the
  emulator's binary translation.
- **Frida** (pinned to **16.7.19** — v17 dropped the global `Java` bridge) to
  attach to the running app and call its own methods.
- **jadx** to read the obfuscated Java.
- **adb** to push candidate faces into the watch's dial cache and to recover it.
- **Python + Pillow/NumPy** to parse, generate, and pixel-diff faces.

## 1. The container

The dial cache stores faces as `0.0_SF15GUC_G12_<id>.bin`. The outer container
turned out to be the "smawf" layout, fully mapped:

```
Header            <HBB>  = (num_frames, num_blocks, fmt=2)
BlockInfo[]       num_blocks × 20 bytes
img_size_info[]   num_frames × u32   (one frame size each)
frames            concatenated frames
```

A `BlockInfo` binds an element type (background, a digit font, a strip, …) to a
run of frames: `img_id` (first frame index), `num_imgs`, geometry, alignment,
and a `compr` code. This part parses and re-emits cleanly.

## 2. The frame — and the codec wall

Each frame is `[fmt byte][header][body]`. The firmware only renders **`compr=8`**
for the complex factory frames — a proprietary 4-line-strip RLE
(`[fmt][…][W u16 BE][H u16 BE][…][stripRows=4][nent][nent × u32 BE offsets][strips]`,
entropy ≈ 7.4). **No encoder for it exists anywhere in the app, the APK, or the
native libraries** — the compression happens on the vendor's server. That is the
wall: you cannot simply re-compress an image into a factory-style frame.

Things tried against that wall, and what the watch did:

| Attempt | Result on hardware |
|---|---|
| `WatchFaceBuilder.build()` (embeds PNG, compr=0) | white screen (firmware reads it as raw RGB565) |
| `BmpConvert` type 3 NO_PACK (per-row RLE) | decodes correctly on PC, but as a face → **crash at 99 %** |
| `compr=4` per-row background | **crash at 99 %**, watch reboot-looped |
| `compr=0 / fmt=1` (65 KB) | **crash at 99 %** |
| `compr=0 / fmt=3`, 466×466 | **crash at 99 %** |
| **`compr=0 / fmt=5`, solid frames** | **OK** |
| **`compr=0 / fmt=5`, 466×466 background (700 KB)** | **OK** |

Each crash was recovered by re-pushing a known-good face to the slot over adb.

### The breakthrough: raw frames already exist in factory faces

A few factory faces store their analog pointers **uncompressed**: `compr=0`,
`fmt=5`. Decoding one of those pointers nailed the format exactly:

```
header (4 bytes): [5][(W*4)&0xFF][((H%8)<<5)|((W*4)>>8)][H//8]
body            : per pixel  RGB565 little-endian (2 B) + alpha (1 B),  no row padding
    total = 4 + W*H*3     (matched 6/6 raw factory frames)
```

**Byte order was pinned by ambiguity-breaking:** read little-endian, a factory
pointer sprite is the watch's orange (#FF9D10); read big-endian it would be
magenta. So: little-endian. That is the entire codec in `g12face/codec.py`, and
it sidesteps the server-only `compr=8` completely — any image can now become a
frame.

## 3. The conversion path inside the app (for reference)

Tracing the (obfuscated) sync path confirmed the picture:

- `convertPng707(File)` → `BmpConvert.bitmapConvertAndCompressBlock(algo, src, dst)`;
  for JL701N it passes `algo=4`, producing a per-row frame (the one that crashes
  as a background). The server/firmware path uses `compr=8` for the real faces.
- **SELinux gotcha:** `BmpConvert`'s source file must live under the app's
  private `files/` dir, or it returns error `-3586`.
- The assembled stream (`WatchFaceHeader` + elements + descriptors + background)
  is written to the app's `files/` before BLE send — i.e. one real sync leaves a
  complete face on disk, no hook required.

None of this is needed to *build* a face once `compr=0 / fmt=5` is known, but it
explains why the naive paths failed.

## 4. The firmware's rendering envelope

Even with a valid codec, the firmware imposes limits learned from the factory
corpus (7 stock faces) and from on-device tests:

- **No factory block exceeds 12 frames.** An early battery strip with 51 frames
  drew *nothing* — outside the envelope. All factory `BatteryStrip`s use exactly
  **6** frames (levels 0/20/40/60/80/100); this project matches that.
- **Numeric blocks have a "no reading" frame.** `HeartRate` always has **11**
  frames: 10 digits + 1 glyph the firmware shows when the sensor has no value.
  With only 10 frames it falls back to a white **"NO DATA"** box. The box was
  first misread as a layout bug; it tracks the live reading appearing and
  disappearing, which is what gave it away.
- `compr=0 / fmt=5` is reliable for **static** imagery and for digit/label
  blocks that respect the frame-count rules; a mismatched dynamic block is where
  "NO DATA" and crashes come from.

## 5. Result

`g12face/build.py` generates a complete face entirely from `compr=0 / fmt=5`
frames — background, fused 24h `Hours`/`Minutes` fonts, localized date,
`HeartRate`/`Calories`/`Distance` digits (with the no-reading glyph), and a
6-level `BatteryStrip` — validated by re-parsing the container and round-tripping
every frame. The default build is the exact one confirmed on hardware.

### Known limits / further work

- Battery resolution is coarse (6 levels) because the strip block is capped at
  6 frames on this firmware.
- The server-only `compr=8` strip RLE remains unencoded; a face is larger than a
  factory one (raw frames) but well within what the firmware accepts.
- A hybrid route — keep custom static art in `compr=0`, transplant *factory*
  dynamic blocks in `compr=8` unchanged — renders every value perfectly, but it
  depends on dumps of your own factory faces and so is not shipped here.
