# textures-01 — Texture Showcase

**Version 0.9.1**


A drop-in effect for [unicorn-viz](https://github.com/iDoMeteor/unicorn-viz).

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

## Hotkeys

No dedicated hotkeys.  Standard `+`/`-` adjust `speed`.

## Tags

`textures` · `audio` · `modern` · `drop-in`

## 2026-05-22 Update

- `Texture Showcase` remains intentionally gentle/ambient and keeps its existing response profile.

> Note: the former `Prism Storm` effect that shipped in this repo has moved to
> `immersive-01` and is now named `Wormhole`.

## Changelog

- **0.9.1** — Speed changes no longer jump the picture: the showcase declares `SPEED_TIME_BIAS` / `SPEED_TIME_SCALE` 1 / 0, so core's `apply_speed` leaves its clock alone (audit 2026-11-26).
- **0.9.0** — added 12 real high-resolution space photographs (nebulae,
  galaxies, star clusters, solar flares, planetary imagery) from the NASA
  Image and Video Library — public domain (CC0), sourced via the
  `images-api.nasa.gov` REST API. See `assets/textures/SOURCES.md` for
  provenance. The prior 20-image set was entirely flat procedural patterns
  (checkers, dots, stripes); this gives the montage real photographic depth
  and variety alongside the geometric set.
- **0.8.0** — initial versioned release.
