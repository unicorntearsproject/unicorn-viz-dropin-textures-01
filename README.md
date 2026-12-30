# textures-01 — Texture Showcase

**Version 0.9.3**


A drop-in effect for [unicorn-viz](https://github.com/unicorntearsproject/unicorn-viz).

## Description

Loads image assets from configurable directories and presents them in an animated, audio-reactive montage with pan/zoom, colour grading, and filmic post-processing. Works as a live wallpaper engine that reacts to music.

## Visual Features

- Smooth pan/zoom Ken Burns motion on each image
- Audio-reactive colour grade (hue shift driven by mid frequencies)
- Beat-triggered cross-dissolve between images
- Configurable asset directories — point at any folder of images
- Vignette and light-leak post-processing

## Audio Reactivity

| Signal  | Effect |
|---------|--------|
| `mid`   | Hue shift / colour grade intensity |
| `beat`  | Cross-dissolve to next image |
| `bass`  | Zoom pulse |

## Config

```toml
[effects.TextureShowcase]
speed          = 1.0            # pan/zoom animation rate
slide_time     = 8.0            # seconds per image before beat-advance
texture_dirs   = "assets/textures"  # comma-separated list of image directories
```

## Adding Images

Place `.png`, `.jpg`, or `.webp` files in any directory listed in `texture_dirs`. They will be picked up automatically on the next run.

Images keep their shape: each one is scaled to cover the screen and the overflow is cropped, never stretched. Decoded images stay in memory between activations (up to 256 MiB, least recently used dropped first); an edited file is noticed because the cache is keyed by the file's contents. The first time a group is shown its images decode on a background thread and the effect stays black until they are ready (well under a second for the shipped set); the render thread only uploads them.

## Hotkeys

No dedicated hotkeys.  Standard `+`/`-` adjust `speed`.

## Tags

`textures` · `audio` · `modern` · `drop-in`

## 2026-05-22 Update

- `Texture Showcase` remains intentionally gentle/ambient and keeps its existing response profile.

> Note: the former `Prism Storm` effect that shipped in this repo has moved to
> `immersive-01` and is now named `Wormhole`.

## Changelog

- **0.9.3** — The first activation of a texture group no longer freezes the picture: its images decode on a background thread and the effect draws black until they are ready, then uploads them on the render thread (about 490 ms of decode on the render thread for the shipped group, now about 10 ms). Two quick activations of the same group share one decode; repeat activations still install at once from the 256 MiB cache (audit 2026-11-27, P2-3).
- **0.9.2** — Each texture now wipes in left to right from the one before it (the wipe ran backwards with a hard cut on every change), textures are cropped to the screen shape instead of stretched, and decoded images are cached across activations (bounded at 256 MiB): a repeat activation takes about 80 ms instead of about 500 ms (audit 2026-11-27, P2-1 to P2-3).
- **0.9.1** — Speed changes no longer jump the picture: the showcase declares `SPEED_TIME_BIAS` / `SPEED_TIME_SCALE` 1 / 0, so core's `apply_speed` leaves its clock alone (audit 2026-11-26).
- **0.9.0** — added 12 real high-resolution space photographs (nebulae,
  galaxies, star clusters, solar flares, planetary imagery) from the NASA
  Image and Video Library — public domain (CC0), sourced via the
  `images-api.nasa.gov` REST API. See `assets/textures/SOURCES.md` for
  provenance. The prior 20-image set was entirely flat procedural patterns
  (checkers, dots, stripes); this gives the montage real photographic depth
  and variety alongside the geometric set.
- **0.8.0** — initial versioned release.
