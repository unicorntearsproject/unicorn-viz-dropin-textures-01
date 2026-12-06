"""Texture Showcase drop-in effect.

Loads texture assets from configurable directories and presents them in an
animated, audio-reactive montage with pan/zoom, color grading, and filmic
transitions.

Loading: when every image of the chosen group is already in the decode cache
the group is uploaded at once.  Otherwise a background thread decodes it
(``_DecodeJob``) and the effect draws black until ``update()`` sees the job
finished and uploads; GL calls stay on the render thread.  Two activations of
the same group while it decodes share one thread.
"""
from __future__ import annotations

__version__ = '0.9.3'

import hashlib
import io
import logging
import threading
from collections import OrderedDict
from pathlib import Path

import moderngl
from PIL import Image

from unicornviz.effects.base import BaseEffect, AudioData

log = logging.getLogger(__name__)

_TEXTURE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga"}

#: Upper bound on decoded pixels kept across activations (RGBA bytes).  The
#: shipped set decodes to about 188 MB, so it fits; a larger user folder
#: falls back to decoding every time instead of growing without limit.
_DECODE_CACHE_MAX_BYTES = 256 * 1024 * 1024

#: Decoded RGBA images keyed by a hash of the file's bytes, least recently
#: used first.  Holds CPU bytes only, never GL objects.  Shared by the render
#: thread and decode threads: touch it only under ``_DECODE_LOCK``.
_DECODED: OrderedDict[str, tuple[tuple[int, int], bytes]] = OrderedDict()
_DECODE_LOCK = threading.Lock()


def _content_key(raw: bytes) -> str:
    return hashlib.blake2b(raw, digest_size=16).hexdigest()


def _cache_get(key: str) -> tuple[tuple[int, int], bytes] | None:
    with _DECODE_LOCK:
        hit = _DECODED.get(key)
        if hit is not None:
            _DECODED.move_to_end(key)
        return hit


def decode_rgba(path: Path) -> tuple[tuple[int, int], bytes]:
    """Return ``(size, rgba_bytes)`` for an image file, cached across activations.

    Decoding the whole group used to cost about 510 ms on every activation
    (audit 2026-11-27, P2-3).  The file is still read and hashed each call
    (a few ms) so an edited file is never served stale; only the decode is
    skipped.  RGBA rather than RGB because the GL upload of 3-component
    rows is several times slower.  Thread-safe; the decode runs outside the
    lock.  Raises whatever PIL raises on a bad file.
    """
    raw = path.read_bytes()
    key = _content_key(raw)
    hit = _cache_get(key)
    if hit is not None:
        return hit
    with Image.open(io.BytesIO(raw)) as img:
        rgba = img.convert("RGBA")
    entry = (rgba.size, rgba.tobytes())
    with _DECODE_LOCK:
        _DECODED[key] = entry
        total = sum(len(data) for _size, data in _DECODED.values())
        while total > _DECODE_CACHE_MAX_BYTES and _DECODED:
            _key, (_size, data) = _DECODED.popitem(last=False)
            total -= len(data)
    return entry


def cached_group(paths: list[Path]) -> list[tuple[tuple[int, int], bytes]] | None:
    """Return the decoded images of *paths* if every one is cached, else None.

    Reads and hashes the files (no decode), stopping at the first miss, so a
    group that is not cached costs one file read on the calling thread.  A
    file that cannot be read counts as a miss; the decode thread logs it.
    """
    out: list[tuple[tuple[int, int], bytes]] = []
    for path in paths:
        try:
            hit = _cache_get(_content_key(path.read_bytes()))
        except OSError:
            return None
        if hit is None:
            return None
        out.append(hit)
    return out


class _DecodeJob:
    """One background decode of a texture group.

    ``results`` holds one ``(size, rgba_bytes)`` per image that decoded, in
    group order; it is written only by the decode thread, before ``event`` is
    set, and read only after.  The job never touches GL.
    """

    __slots__ = ('event', 'results')

    def __init__(self) -> None:
        self.event = threading.Event()
        self.results: list[tuple[tuple[int, int], bytes]] = []


#: Running decode jobs keyed by the group's path tuple, so a second activation
#: of a group that is still decoding joins the job instead of starting
#: another thread.  Guarded by ``_DECODE_LOCK``.
_JOBS: dict[tuple[str, ...], _DecodeJob] = {}


def start_group_decode(paths: list[Path]) -> _DecodeJob:
    """Decode *paths* on a background thread, or join the job already doing so."""
    key = tuple(str(p) for p in paths)
    with _DECODE_LOCK:
        job = _JOBS.get(key)
        if job is not None:
            return job
        job = _JOBS[key] = _DecodeJob()

    def _run() -> None:
        try:
            for path in paths:
                try:
                    job.results.append(decode_rgba(path))
                except Exception as exc:
                    log.warning("TextureShowcase: failed to load %s: %s", path, exc)
        finally:
            with _DECODE_LOCK:
                _JOBS.pop(key, None)
            job.event.set()

    threading.Thread(target=_run, daemon=True, name='tex-decode').start()
    return job


def scan_groups(root: Path) -> list[list[Path]]:
    """Directory-group playback: each subdirectory containing textures is one
    group; all loose textures directly in ``root`` form one shared group.
    Returns a list of non-empty groups (empty when none). Pure/testable."""
    if not root.exists() or not root.is_dir():
        return []
    groups: list[list[Path]] = []
    loose: list[Path] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir():
            texs = sorted(
                (p for p in entry.rglob("*")
                 if p.is_file() and p.suffix.lower() in _TEXTURE_EXTS),
                key=lambda p: str(p).lower(),
            )
            if texs:
                groups.append(texs)
        elif entry.is_file() and entry.suffix.lower() in _TEXTURE_EXTS:
            loose.append(entry)
    if loose:
        groups.append(loose)
    return groups


_VERT = """
#version 330
in vec2 in_vert;
out vec2 v_uv;
void main() {
    v_uv = in_vert * 0.5 + 0.5;
    gl_Position = vec4(in_vert, 0.0, 1.0);
}
"""

_FRAG = """
#version 330
uniform sampler2D texA;
uniform sampler2D texB;
uniform float iTime;
uniform float iBass;
uniform float iMid;
uniform float iTreble;
uniform float iMix;
uniform vec2  iResolution;
uniform float iZoom;
in vec2 v_uv;
out vec4 fragColor;

vec3 palette(float t) {
    vec3 a = vec3(0.5);
    vec3 b = vec3(0.5);
    vec3 c = vec3(1.0);
    vec3 d = vec3(0.22, 0.1, 0.3);
    return a + b * cos(6.28318 * (c * t + d));
}

vec2 cover_uv(vec2 uv, vec2 texSize, vec2 outSize) {
    float inAspect = texSize.x / max(texSize.y, 1.0);
    float outAspect = outSize.x / max(outSize.y, 1.0);
    vec2 st = uv;
    if (inAspect > outAspect) {
        float s = outAspect / inAspect;
        st.x = (uv.x - 0.5) * s + 0.5;
    } else {
        float s = inAspect / outAspect;
        st.y = (uv.y - 0.5) * s + 0.5;
    }
    return st;
}

vec3 sampleWarped(sampler2D tex, vec2 uv, float t, float amp, float phase) {
    vec2 w = uv;
    w += vec2(
        sin((uv.y + phase) * 8.0 + t * 1.2),
        cos((uv.x + phase) * 9.0 - t * 1.0)
    ) * amp;
    return texture(tex, w).rgb;
}

void main() {
    vec2 uv = v_uv;
    uv = (uv - 0.5) / max(iZoom, 0.01) + 0.5;
    float t = iTime;

    vec2 panA = vec2(sin(t * 0.31), cos(t * 0.27)) * (0.05 + iBass * 0.03);
    vec2 panB = vec2(cos(t * 0.23), sin(t * 0.29)) * (0.05 + iMid * 0.03);
    float zoomA = 1.0 + 0.08 * sin(t * 0.21) + iTreble * 0.04;
    float zoomB = 1.0 + 0.08 * cos(t * 0.19) + iBass * 0.04;

    vec2 uA = (uv - 0.5) / zoomA + 0.5 + panA;
    vec2 uB = (uv - 0.5) / zoomB + 0.5 + panB;
    // Crop each texture to the screen shape instead of stretching it.
    uA = cover_uv(uA, vec2(textureSize(texA, 0)), iResolution);
    uB = cover_uv(uB, vec2(textureSize(texB, 0)), iResolution);

    vec3 a = sampleWarped(texA, uA, t, 0.004 + iTreble * 0.008, 0.1);
    vec3 b = sampleWarped(texB, uB, t, 0.004 + iBass * 0.008, 0.3);

    // Wipe from texA (iMix = 0, all A) to texB (iMix = 1, all B), sweeping
    // left to right across the screen; the edge starts and ends off screen
    // so the cycle boundary (B becomes the new A) is seamless.
    float edge = mix(-0.2, 1.2, smoothstep(0.0, 1.0, iMix));
    float noise = fract(sin(dot(uv * 200.0, vec2(12.9898, 78.233))) * 43758.5453);
    float blend = 1.0 - smoothstep(edge - 0.15, edge + 0.15,
                                   v_uv.x + (noise - 0.5) * 0.07);

    vec3 col = mix(a, b, blend);

    // subtle grade + audio tint
    float grade = 0.08 + iBass * 0.08 + iTreble * 0.05;
    col = mix(col, col * palette(t * 0.05 + uv.y * 0.3), grade);

    // vignette
    vec2 p = uv * 2.0 - 1.0;
    float vig = 1.0 - dot(p, p) * 0.22;
    col *= vig;

    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
"""


class TextureShowcase(BaseEffect):
    NAME = "Texture Showcase"
    AUTHOR = "unicorn-viz drop-in"
    TAGS = ['media', 'textures', 'modern', 'groovy']
    # Motion is CPU-integrated: a speed change leaves self.time alone.
    SPEED_TIME_BIAS = 1.0
    SPEED_TIME_SCALE = 0.0

    def _init(self) -> None:
        self.parameters = {
            "speed": float(self.config.get("speed", 1.0)),
            "mix_time": float(self.config.get("mix_time", 7.0)),
            "zoom": float(self.config.get("zoom", 1.0)),
        }

        self._prog = self._make_program(_VERT, _FRAG)
        self._vao, self._vbo = self._fullscreen_quad(self._prog)

        self._textures: list[moderngl.Texture] = []
        self._group_order: list[int] = []
        self._order_pos = 0
        self._current = 0
        self._next = 1
        self._timer = 0.0
        self._mix = 0.0
        self._bass = 0.0
        self._mid = 0.0
        self._treble = 0.0
        self._pending: _DecodeJob | None = None   # group still decoding off-thread
        self._group_label = ""

        self._load_textures()

    def _texture_dirs(self) -> list[Path]:
        default_dir = Path(__file__).resolve().parent / "assets" / "textures"
        dirs_raw = self.config.get("texture_dirs", "")
        dirs: list[Path] = [default_dir]
        if isinstance(dirs_raw, str) and dirs_raw.strip():
            for d in dirs_raw.split(","):
                p = Path(d.strip()).expanduser()
                if p.exists():
                    dirs.append(p)
        # de-dup preserving order
        seen = set()
        uniq: list[Path] = []
        for d in dirs:
            key = str(d.resolve()) if d.exists() else str(d)
            if key not in seen:
                seen.add(key)
                uniq.append(d)
        return uniq

    def _load_textures(self) -> None:
        # Build directory groups across all texture dirs (each subdir is a group;
        # loose textures per dir form that dir's shared group), then play just
        # one randomly chosen group for this activation.
        groups: list[list[Path]] = []
        for d in self._texture_dirs():
            groups.extend(scan_groups(d))

        if not groups:
            log.warning("TextureShowcase: no textures found")
            tex = self.ctx.texture((1, 1), 3, bytes([255, 0, 255]))
            tex.filter = moderngl.LINEAR, moderngl.LINEAR
            self._textures = [tex]
            self._group_order = [0]
            self._order_pos = 0
            self._current = 0
            self._next = 0
            return

        gi = int(self.rng.integers(len(groups)))
        self._group_label = f"group {gi + 1}/{len(groups)}"
        decoded = cached_group(groups[gi])
        if decoded is not None:
            self._upload(decoded)
            return
        # Not cached yet: decode off the render thread and draw black until
        # it lands.  Decoding here froze the picture for about 490 ms on the
        # first activation of the shipped group (audit 2026-11-27, P2-3).
        self._pending = start_group_decode(groups[gi])
        tex = self.ctx.texture((1, 1), 3, bytes(3))
        tex.filter = moderngl.LINEAR, moderngl.LINEAR
        self._textures = [tex]
        self._group_order = [0]
        self._order_pos = self._current = self._next = 0

    def _upload(self, decoded: list[tuple[tuple[int, int], bytes]]) -> None:
        """Upload decoded images (render thread) and shuffle this activation's order."""
        for tex in self._textures:
            tex.release()
        self._textures = []
        for size, data in decoded:
            try:
                tex = self.ctx.texture(size, 4, data)
                tex.filter = moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR
                tex.build_mipmaps()
                self._textures.append(tex)
            except Exception as exc:
                log.warning("TextureShowcase: failed to upload a texture: %s", exc)

        if not self._textures:
            tex = self.ctx.texture((1, 1), 3, bytes([255, 0, 255]))
            tex.filter = moderngl.LINEAR, moderngl.LINEAR
            self._textures = [tex]
        n = len(self._textures)
        self._group_order = [int(i) for i in self.rng.permutation(n)]
        self._order_pos = 0
        self._current = self._group_order[0]
        self._next = self._group_order[1 % n]
        log.info("TextureShowcase: %s (%d textures)", self._group_label, n)

    def _advance_group(self) -> None:
        """Advance to the next texture in the shuffled group (reshuffle on wrap)."""
        if not self._group_order:
            return
        self._order_pos += 1
        if self._order_pos >= len(self._group_order):
            self._order_pos = 0
            if len(self._group_order) > 1:
                last = self._group_order[-1]
                self._group_order = [int(i) for i in self.rng.permutation(self._group_order)]
                if self._group_order[0] == last:
                    self._group_order[0], self._group_order[-1] = (
                        self._group_order[-1], self._group_order[0])
        self._current = self._group_order[self._order_pos]
        self._next = self._group_order[(self._order_pos + 1) % len(self._group_order)]

    def update(self, dt: float, audio: AudioData) -> None:
        super().update(dt, audio)
        self._bass = audio.bass
        self._mid = audio.mid
        self._treble = audio.treble
        if self._pending is not None and self._pending.event.is_set():
            job, self._pending = self._pending, None
            self._upload(job.results)
            self._timer = 0.0     # the first texture starts a fresh cycle

        self._timer += dt * max(0.1, self.parameters["speed"])
        mix_time = max(1.0, self.parameters["mix_time"])
        phase = self._timer / mix_time

        if phase >= 1.0:
            self._timer = 0.0
            self._mix = 0.0
            self._advance_group()
        else:
            self._mix = phase

    def render(self) -> None:
        tex_a = self._textures[self._current]
        tex_b = self._textures[self._next]
        tex_a.use(location=0)
        tex_b.use(location=1)

        def set_uniform(name: str, value) -> None:
            try:
                self._prog[name].value = value
            except KeyError:
                pass

        set_uniform("texA", 0)
        set_uniform("texB", 1)
        set_uniform("iTime", self.time)
        set_uniform("iBass", self._bass)
        set_uniform("iMid", self._mid)
        set_uniform("iTreble", self._treble)
        set_uniform("iMix", self._mix)
        set_uniform("iResolution", (float(self.width), float(self.height)))
        set_uniform("iZoom", float(self.parameters["zoom"]))

        self._vao.render(moderngl.TRIANGLE_STRIP)

    def destroy(self) -> None:
        for tex in self._textures:
            tex.release()
        self._vao.release()
        self._vbo.release()
        self._prog.release()
