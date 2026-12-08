#!/usr/bin/env python3
"""
CHRISTMAS FERRIS WHEEL
a snowy christmas night in 3D ascii pixels -- a seamless loop, drawn in code

Every frame is rendered as a small RGB "pixel" image, then each pixel becomes
an ASCII character (brightness picks the glyph, the pixel colour tints it).
The ferris wheel, its gondolas and the Christmas tree are real 3D geometry,
projected with perspective; the camera drifts so the layers parallax.

  python christmas_ferris_wheel.py                    play in the terminal (Ctrl+C to quit)
  python christmas_ferris_wheel.py --export out.mp4   render the loop to a video (needs ffmpeg)
  python christmas_ferris_wheel.py --export out.gif   render the loop to a GIF (Pillow only)
  python christmas_ferris_wheel.py --png still.png --at 6.5   one frame as an image

Needs: numpy (and Pillow for --export / --png).  Win / Mac / Linux.
"""
import argparse
import math
import os
import shutil
import subprocess
import sys
import time

import numpy as np

# ----------------------------------------------------------------------------
# constants
# ----------------------------------------------------------------------------
DW, DH = 160.0, 128.0          # design space (square units); scene is drawn in these
LOOP = 24.0                    # seconds; everything is periodic in LOOP -> seamless
TAU = 2.0 * math.pi
RAMP = " .,:;-~=+*ox%#@"       # dark -> bright
RAMP_CODES = np.array([ord(c) for c in RAMP], np.int32)

RED = np.array([1.00, 0.16, 0.14], np.float32)
GREEN = np.array([0.18, 0.95, 0.35], np.float32)
GOLD = np.array([1.00, 0.78, 0.22], np.float32)
BLUE = np.array([0.35, 0.62, 1.00], np.float32)
PINK = np.array([1.00, 0.45, 0.85], np.float32)
WARM = np.array([1.00, 0.72, 0.36], np.float32)
SNOW = np.array([0.82, 0.88, 1.00], np.float32)
XMAS = np.stack([RED, GREEN, GOLD])
LIGHTS = np.stack([RED, GREEN, GOLD, BLUE, PINK])


def per(t, n=1, phase=0.0):
    """A sine that repeats exactly n times per loop (keeps the loop seamless)."""
    return math.sin(TAU * n * t / LOOP + phase)


# ----------------------------------------------------------------------------
# canvas: an RGB pixel grid + optional per-cell character overrides
# ----------------------------------------------------------------------------
class Canvas:
    def __init__(self, cols, rows):
        self.W, self.H = cols, rows
        self.sx, self.sy = cols / DW, rows / DH
        cx = (np.arange(cols) + 0.5) / self.sx
        cy = (np.arange(rows) + 0.5) / self.sy
        self.X, self.Y = np.meshgrid(cx.astype(np.float32), cy.astype(np.float32))
        self.rgb = np.zeros((rows, cols, 3), np.float32)
        self.ch = np.zeros((rows, cols), np.int32)          # 0 = use brightness ramp
        rng = np.random.default_rng(3)
        self.dither = (rng.random((rows, cols)).astype(np.float32) - 0.5) * 0.06

    def clear(self):
        self.rgb[:] = 0
        self.ch[:] = 0

    # -- low level ----------------------------------------------------------
    def _cells(self, x, y):
        c = np.floor(np.asarray(x, np.float32) * self.sx).astype(np.int32)
        r = np.floor(np.asarray(y, np.float32) * self.sy).astype(np.int32)
        m = (c >= 0) & (c < self.W) & (r >= 0) & (r < self.H)
        return c[m], r[m], m

    def put(self, x, y, color, char=0, alpha=1.0):
        x = np.atleast_1d(np.asarray(x, np.float32))
        y = np.atleast_1d(np.asarray(y, np.float32))
        c, r, m = self._cells(x, y)
        if len(c) == 0:
            return
        col = np.asarray(color, np.float32)
        if col.ndim == 2:
            col = col[m]
        if alpha >= 1.0:
            self.rgb[r, c] = col
        else:
            self.rgb[r, c] = self.rgb[r, c] * (1 - alpha) + col * alpha
        if isinstance(char, str):
            char = ord(char)
        ch = np.asarray(char)
        if ch.ndim == 1:
            ch = ch[m]
        self.ch[r, c] = ch

    def text(self, col, row, s, color, transparent=" "):
        """Write a string at cell coordinates. color: rgb or a function(i, ch)->rgb."""
        for i, chr_ in enumerate(s):
            c = col + i
            if chr_ == transparent or not (0 <= c < self.W and 0 <= row < self.H):
                continue
            self.rgb[row, c] = color(i, chr_) if callable(color) else color
            self.ch[row, c] = ord(chr_)

    def sprite(self, ccol, row, lines, colors, default):
        """Draw a multi-line sprite centred horizontally on cell column ccol."""
        for j, line in enumerate(lines):
            start = ccol - len(line) // 2
            self.text(start, row + j, line, lambda i, ch: colors.get(ch, default))

    # -- primitives ---------------------------------------------------------
    def line(self, x0, y0, x1, y1, color, char="auto"):
        dxc, dyc = (x1 - x0) * self.sx, (y1 - y0) * self.sy
        n = int(max(abs(dxc), abs(dyc)) * 1.4) + 2
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        if char == "auto":
            a = math.degrees(math.atan2(-dyc * 2.0, dxc)) % 180.0
            char = "-" if (a < 22.5 or a >= 157.5) else "/" if a < 67.5 else "|" if a < 112.5 else "\\"
        self.put(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, color, char or 0)

    def glow(self, x, y, rx, color, strength, ry=None):
        ry = rx if ry is None else ry
        c0 = max(int((x - 3 * rx) * self.sx), 0)
        c1 = min(int((x + 3 * rx) * self.sx) + 1, self.W)
        r0 = max(int((y - 3 * ry) * self.sy), 0)
        r1 = min(int((y + 3 * ry) * self.sy) + 1, self.H)
        if c0 >= c1 or r0 >= r1:
            return
        X = self.X[r0:r1, c0:c1]
        Y = self.Y[r0:r1, c0:c1]
        g = np.exp(-(((X - x) / rx) ** 2 + ((Y - y) / ry) ** 2)) * strength
        self.rgb[r0:r1, c0:c1] += g[..., None] * np.asarray(color, np.float32)

    # -- to characters --------------------------------------------------------
    def resolve(self):
        """-> (codepoints[H,W] int32, colours[H,W,3] uint8)"""
        rgb = np.clip(self.rgb, 0.0, None)
        lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
        lvl = np.clip(np.power(np.clip(lum, 0, 1), 0.8) + self.dither, 0.0, 0.999)
        codes = RAMP_CODES[(lvl * len(RAMP)).astype(np.int32)]
        codes = np.where(self.ch > 0, self.ch, codes)
        # keep the hue, lift the value: the glyph already carries brightness
        mx = rgb.max(axis=-1, keepdims=True)
        lift = np.clip(np.power(np.clip(mx, 0, 1), 0.55) * 1.1, 0, 1)
        col = rgb / np.maximum(mx, 1e-5) * lift
        col = np.clip(col + np.clip(mx - 1.0, 0, 1) * 0.5, 0, 1)   # blown-out -> whiter
        return codes, (col * 255).astype(np.uint8)


# ----------------------------------------------------------------------------
# the scene
# ----------------------------------------------------------------------------
def hill(x):
    return 77 + 3.5 * np.sin(x * 0.045 + 0.5) + 1.8 * np.sin(x * 0.11 + 2.0)


class Scene:
    def __init__(self, seed=12):
        rng = np.random.default_rng(seed)
        # stars
        n = 110
        self.stars = dict(
            x=rng.uniform(0, DW, n), y=rng.uniform(0, 70, n) ** 1.0,
            b=rng.uniform(0.25, 1.0, n), f=rng.integers(1, 5, n), p=rng.uniform(0, TAU, n))
        # town on the hill: two rows of houses
        self.houses = []
        for row, (dy, scale, shade) in enumerate([(0.0, 0.8, 0.7), (4.0, 1.0, 1.0)]):
            x = rng.uniform(-4, 2)
            while x < DW + 10:
                w = rng.uniform(5, 8) * scale
                h = rng.uniform(4, 7) * scale
                wins = []
                for _ in range(rng.integers(1, 4)):
                    wins.append((rng.uniform(0.2, 0.8), rng.uniform(0.35, 0.75),
                                 rng.random() < 0.85, int(rng.integers(1, 4)), rng.uniform(0, TAU)))
                self.houses.append(dict(x=x, w=w, h=h, dy=dy, shade=shade, wins=wins,
                                        body=rng.uniform(0.6, 1.0)))
                x += w + rng.uniform(0.5, 3.5)
        # ground glints
        n = 60
        self.glints = dict(x=rng.uniform(0, DW, n), y=rng.uniform(92, DH, n),
                           f=rng.integers(1, 6, n), p=rng.uniform(0, TAU, n))
        # tree lights (on the 3D cone)
        n = 54
        self.tlights = dict(h=rng.uniform(0.08, 0.97, n), a=rng.uniform(0, TAU, n),
                            c=rng.integers(0, len(LIGHTS), n), f=rng.integers(1, 5, n),
                            p=rng.uniform(0, TAU, n))
        # snow: depth z in [0,1], 1 = closest to camera
        n = 520
        z = rng.random(n) ** 1.6
        self.snow = dict(x=rng.uniform(0, DW, n), y=rng.uniform(0, DH, n), z=z,
                         laps=1 + (z * 3.2).astype(int), sw=rng.integers(1, 4, n),
                         amp=0.8 + 2.5 * z, p=rng.uniform(0, TAU, n))

    # ------------------------------------------------------------------ frame
    def render(self, cv, t, text=True):
        cv.clear()
        t = t % LOOP                       # t and t+LOOP must give the identical frame
        cam = 4.0 * per(t, 1)              # camera drift -> parallax between layers
        self.sky(cv, t, cam)
        self.town(cv, t, cam)
        self.ground(cv, t, cam)
        self.lamp(cv, t, cam)
        self.wheel(cv, t, cam)
        self.tree(cv, t, cam)
        self.flakes(cv, t, cam)
        if text:
            self.caption(cv, t)

    # ------------------------------------------------------------------ sky
    def sky(self, cv, t, cam):
        k = np.clip(cv.Y / 86.0, 0, 1)[..., None] ** 1.7
        top = np.array([0.008, 0.012, 0.05], np.float32)
        hor = np.array([0.10, 0.08, 0.22], np.float32)
        cv.rgb[:] = top * (1 - k) + hor * k
        # faint aurora ribbon
        band = np.exp(-((cv.Y - (24 + 6 * np.sin(cv.X * 0.04 + TAU * t / LOOP))) / 7.0) ** 2)
        cv.rgb += band[..., None] * np.array([0.02, 0.07, 0.06], np.float32)

        s = self.stars
        tw = 0.55 + 0.45 * np.sin(TAU * s["f"] * t / LOOP + s["p"])
        b = s["b"] * tw
        chars = np.where(b > 0.75, ord("*"), np.where(b > 0.45, ord("+"), ord(".")))
        col = (b[:, None] * np.array([0.85, 0.9, 1.0]))
        cv.put(s["x"] + cam * 0.05, s["y"], col, chars)

        # moon
        mx, my, mr = 66 + cam * 0.08, 17.0, 7.0
        cv.glow(mx, my, 16, np.array([0.55, 0.55, 0.7]), 0.22)
        d = np.hypot(cv.X - mx, cv.Y - my)
        disk = d < mr
        shade = 0.85 + 0.15 * np.clip((mx - cv.X) / mr, -1, 1)
        moon = np.array([1.0, 0.95, 0.78], np.float32)[None, None] * shade[..., None]
        for cx_, cy_, cr in ((-2.5, -1.5, 2.0), (2.5, 2.5, 1.6), (1.0, -3.5, 1.1)):
            crater = np.hypot(cv.X - mx - cx_, cv.Y - my - cy_) < cr
            moon = np.where(crater[..., None], moon * 0.82, moon)
        cv.rgb[disk] = moon[disk]
        cv.ch[disk] = 0

    # ------------------------------------------------------------------ town
    def town(self, cv, t, cam):
        off = cam * 0.25
        hy = hill(cv.X - off)
        m = cv.Y > hy
        depth = np.clip((cv.Y - hy) / 14.0, 0, 1)[..., None]
        cv.rgb[m] = (np.array([0.24, 0.26, 0.48]) * (1 - depth) + np.array([0.11, 0.11, 0.24]) * depth)[m]
        cv.ch[m] = 0
        for h in self.houses:
            x0 = h["x"] + off
            x1 = x0 + h["w"]
            base = float(hill(h["x"] + h["w"] / 2)) + 2.0 + h["dy"]
            top = base - h["h"]
            body = (cv.X >= x0) & (cv.X < x1) & (cv.Y >= top) & (cv.Y < base)
            cv.rgb[body] = np.array([0.09, 0.07, 0.13]) * h["body"] * h["shade"]
            cv.ch[body] = 0
            # snowy pitched roof
            cxh, rh = (x0 + x1) / 2, h["w"] * 0.45
            roof = (cv.Y < top) & (cv.Y >= top - rh) & (np.abs(cv.X - cxh) <= (cv.Y - (top - rh)) * 1.15 + 0.4)
            cv.rgb[roof] = np.array([0.55, 0.6, 0.9]) * h["shade"]
            cv.ch[roof] = 0
            for (wx, wy, on, f, p) in h["wins"]:
                lit = on and (math.sin(TAU * f * t / LOOP + p) > -0.85)
                if lit:
                    px, py = x0 + wx * h["w"], top + wy * h["h"]
                    cv.put(px, py, WARM * h["shade"] * (0.85 + 0.15 * per(t, f * 3, p)), "#")
                    cv.glow(px, py, 1.6, WARM, 0.12 * h["shade"])
        # little church with steeple
        sx = 20 + off
        sb = float(hill(20)) + 2
        cv.line(sx, sb - 9, sx, sb - 17, np.array([0.5, 0.55, 0.85]), "|")
        cv.put(sx, sb - 18, GOLD, "+")
        roof = (cv.Y < sb - 6) & (cv.Y >= sb - 13) & (np.abs(cv.X - sx) <= (cv.Y - (sb - 13)) * 0.5)
        cv.rgb[roof] = np.array([0.5, 0.55, 0.85])
        cv.ch[roof] = 0
        cv.put(sx, sb - 4, WARM, "#")

    # ------------------------------------------------------------------ ground
    def ground(self, cv, t, cam):
        gy = 90 + 1.5 * np.sin((cv.X - cam * 0.6) * 0.03)
        m = cv.Y > gy
        k = np.clip((cv.Y - 90) / (DH - 90), 0, 1)[..., None]
        col = np.array([0.20, 0.22, 0.44]) * (1 - k) + np.array([0.40, 0.43, 0.74]) * k
        col = col * (0.92 + 0.08 * np.sin(cv.X * 0.35 + cv.Y * 0.9))[..., None]   # drift ripples
        cv.rgb[m] = col[m]
        cv.ch[m] = 0
        g = self.glints
        b = np.clip(np.sin(TAU * g["f"] * t / LOOP + g["p"]), 0, 1) ** 4
        keep = b > 0.25
        cv.put(g["x"][keep] + cam * 0.8, g["y"][keep],
               b[keep, None] * np.array([0.9, 0.95, 1.0]), "'")

    # ------------------------------------------------------------------ lamp post
    def lamp(self, cv, t, cam):
        x = 72 + cam * 0.75
        flick = 0.92 + 0.08 * per(t, 13) * per(t, 7)
        cv.glow(x, 101, 14, WARM, 0.32 * flick, ry=4)     # pool of light on the snow
        cv.glow(x, 76, 9, WARM, 0.40 * flick)
        cv.line(x, 79, x, 101, np.array([0.10, 0.10, 0.16]), "|")
        r = int(76 * cv.sy)
        c = int(x * cv.sx)
        cv.text(c - 1, r - 1, "_^_", np.array([0.15, 0.15, 0.22]))
        cv.text(c - 1, r, "[#]", lambda i, ch: WARM * 1.3 if ch == "#" else np.array([0.2, 0.18, 0.25]))

    # ------------------------------------------------------------------ ferris wheel (3D)
    def wheel(self, cv, t, cam):
        CX, CY = 108 + cam * 0.55, 49.0
        R, D, PD = 30.0, 5.0, 95.0           # radius, half axle width, perspective distance
        psi = 0.55 + 0.12 * per(t, 1, 0.7)    # yaw: we see the wheel at an angle
        phi = TAU * t / LOOP                  # one full revolution per loop
        cps, sps = math.cos(psi), math.sin(psi)
        zmax = R * sps + D

        def proj(lx, ly, lz):
            xr = lx * cps - lz * sps
            zr = lx * sps + lz * cps
            k = PD / (PD + zr)
            return CX + xr * k, CY + ly * k, zr

        def shade(zr):
            return 1.0 - 0.45 * (zr + zmax) / (2 * zmax)

        steel = np.array([0.80, 0.86, 1.15], np.float32)

        # light spill on the snow under the wheel, slowly changing colour
        mix = XMAS[int(t / LOOP * 12) % 3] * 0.5 + GOLD * 0.5
        cv.glow(CX, 96, 26, mix, 0.16, ry=4)

        def legs(s):
            top = proj(0, 0, s * (D + 1.5))
            for fx in (-17.0, 17.0):
                foot = proj(fx, 47, s * (D + 7))
                cv.line(top[0], top[1], foot[0], foot[1], steel * 0.45 * shade(foot[2]))

        def ring(s, rad, bright):
            th = np.linspace(0, TAU, 49) + phi
            px, py, pz = proj(rad * np.cos(th), rad * np.sin(th), s * D)
            for j in range(48):
                cv.line(px[j], py[j], px[j + 1], py[j + 1], steel * bright * shade(pz[j]))

        def spokes(s, bright):
            hx, hy, _ = proj(0, 0, s * D)
            for k in range(12):
                th = phi + k * TAU / 12
                px, py, pz = proj(R * math.cos(th), R * math.sin(th), s * D)
                cv.line(hx, hy, px, py, steel * bright * 0.7 * shade(pz))
                # truss diagonal between inner and outer ring
                th2 = th + TAU / 24
                qx, qy, _ = proj(0.82 * R * math.cos(th2), 0.82 * R * math.sin(th2), s * D)
                cv.line(px, py, qx, qy, steel * bright * 0.6 * shade(pz))

        def bulbs(s, front):
            n = 36
            i = np.arange(n)
            th = phi + i * TAU / n
            px, py, pz = proj((R + 0.6) * np.cos(th), (R + 0.6) * np.sin(th), s * D)
            b = 0.25 + 0.75 * (0.5 + 0.5 * np.cos(TAU * (3 * i / n - 12 * t / LOOP))) ** 2
            col = XMAS[i % 3] * (b * shade(pz))[:, None] * (1.0 if front else 0.55)
            if front:
                chars = np.where(b > 0.6, ord("@"), ord("o"))
            else:
                chars = np.where(b > 0.6, ord("o"), ord("."))
            for j in np.nonzero(b > 0.55)[0]:
                cv.glow(px[j], py[j], 2.2, XMAS[j % 3], (0.28 if front else 0.12) * b[j])
            cv.put(px, py, col, chars)

        def gondolas():
            items = []
            for k in range(12):
                th = phi + k * TAU / 12
                ax, ay, az = proj(R * math.cos(th), R * math.sin(th), 0.0)
                items.append((az, ax, ay, k))
            items.sort(reverse=True)                      # far first
            big = cv.W >= 230
            for az, ax, ay, k in items:
                body = XMAS[k % 3] * shade(az) * 0.9
                roof = SNOW * shade(az)
                win = WARM * (1.1 if (k + int(t / LOOP * 49)) % 7 else 0.6)
                c, r = int(ax * cv.sx), int(ay * cv.sy)
                lines = ([" | ", "/^^^^^\\", "|[o|o]|", "\\_____/"] if big else
                         ["|", "/^^^\\", "|o o|", "\\___/"])
                cv.sprite(c, r, lines, {"^": roof, "o": win, "|": body, "[": body,
                                        "]": body, "_": body}, body)
                cv.put(ax, ay, steel * shade(az), "o")
                cv.glow(ax, ay + 2.5 * 2 / cv.sy / 2, 2.5, WARM, 0.08)

        legs(+1)
        ring(+1, R, 0.55)
        ring(+1, R * 0.82, 0.4)
        spokes(+1, 0.55)
        bulbs(+1, False)
        for k in range(12):                               # cross beams between the two rims
            th = phi + k * TAU / 12
            a = proj(R * math.cos(th), R * math.sin(th), D)
            b = proj(R * math.cos(th), R * math.sin(th), -D)
            cv.line(a[0], a[1], b[0], b[1], steel * 0.5 * shade(a[2]))
        gondolas()
        ring(-1, R, 1.0)
        ring(-1, R * 0.82, 0.75)
        spokes(-1, 1.0)
        bulbs(-1, True)
        legs(-1)
        cv.line(CX - 24, 96, CX + 24, 96, np.array([0.30, 0.30, 0.45]), "=")   # platform

        # christmas star on the hub
        hx, hy, _ = proj(0, 0, -D - 1)
        pulse = 0.75 + 0.25 * per(t, 8)
        cv.glow(hx, hy, 6, GOLD, 0.55 * pulse)
        c, r = int(hx * cv.sx), int(hy * cv.sy)
        rays = ["\\|/", "-*-", "/|\\"] if per(t, 16) > -0.2 else [" | ", "-*-", " | "]
        cv.sprite(c, r - 1, rays, {"*": np.array([1.4, 1.3, 1.0])}, GOLD * pulse)

    # ------------------------------------------------------------------ christmas tree (3D cone)
    def tree(self, cv, t, cam):
        TX, TOP, BASE, BR = 33 + cam * 1.0, 42.0, 110.0, 21.0
        TIERS = 5
        rot = TAU * t / LOOP

        def radius(h):
            f = (h * TIERS) % 1.0
            return np.maximum(BR * h * (0.6 + 0.4 * f), 1.2 * (h >= 0)), f

        cv.glow(TX, BASE, 22, np.array([1.0, 0.55, 0.35]), 0.18, ry=5)     # warm light on the snow

        # trunk
        tr = (np.abs(cv.X - TX) < 2.2) & (cv.Y >= BASE - 2) & (cv.Y < BASE + 5)
        cv.rgb[tr] = np.array([0.30, 0.16, 0.08])
        cv.ch[tr] = ord("H")

        # body: every pixel inside the silhouette knows which bit of cone it sees
        c0, c1 = max(int((TX - BR - 1) * cv.sx), 0), min(int((TX + BR + 1) * cv.sx) + 1, cv.W)
        r0, r1 = max(int((TOP - 1) * cv.sy), 0), min(int((BASE + 1) * cv.sy) + 1, cv.H)
        X, Y = cv.X[r0:r1, c0:c1], cv.Y[r0:r1, c0:c1]
        h = (Y - TOP) / (BASE - TOP)
        rad, f = radius(h)
        u = (X - TX) / np.maximum(rad, 1e-3)
        inside = (h >= 0) & (h <= 1) & (np.abs(u) <= 1)
        a = np.arcsin(np.clip(u, -1, 1))                       # azimuth facing us
        light = 0.45 + 0.55 * np.clip(np.cos(a + 0.7), 0, 1)
        tex = 0.5 + 0.5 * np.sin(9 * (a - rot) + h * 34)     # needles turn with the tree
        col = np.array([0.10, 0.50, 0.20])[None, None] * (light * (0.6 + 0.7 * tex))[..., None]
        lip = np.clip((f - 0.78) / 0.22, 0, 1)[..., None] * light[..., None]  # snow on tier edges
        col = col * (1 - lip) + np.array([0.70, 0.76, 1.0]) * lip
        chars = np.where(np.abs(u) > 0.9, np.where(u < 0, ord("/"), ord("\\")),
                         np.where(tex > 0.62, ord("^"), 0))
        chars = np.where(lip[..., 0] > 0.5, 0, chars)
        sub_rgb, sub_ch = cv.rgb[r0:r1, c0:c1], cv.ch[r0:r1, c0:c1]
        sub_rgb[inside] = col[inside]
        sub_ch[inside] = chars[inside]

        def on_cone(hh, az):
            rr, _ = radius(hh)
            return TX + rr * np.sin(az), TOP + hh * (BASE - TOP), np.cos(az)   # depth: >0 faces us

        # tinsel garland spirals around the cone
        s = np.linspace(0, 1, 900)
        for g, (col_, ch_) in enumerate(((GOLD, "~"), (np.array([0.8, 0.85, 1.0]), "."))):
            hh = 0.06 + 0.92 * s
            gx, gy, gz = on_cone(hh, s * TAU * 4.5 + rot + g * math.pi)
            front = gz > 0.05
            cv.put(gx[front], gy[front], col_ * (0.55 + 0.45 * gz[front, None]), ch_)

        # twinkling lights
        L = self.tlights
        lx, ly, lz = on_cone(L["h"], L["a"] + rot)
        b = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(TAU * L["f"] * t / LOOP * 3 + L["p"]))
        vis = lz > 0.05
        for j in np.nonzero(vis)[0]:
            cv.glow(lx[j], ly[j], 2.0, LIGHTS[L["c"][j]], 0.35 * b[j] * lz[j])
        chars = np.where(b > 0.7, ord("@"), ord("o"))
        cv.put(lx[vis], ly[vis], LIGHTS[L["c"][vis]] * (b[vis] * (0.5 + 0.5 * lz[vis]))[:, None] * 1.3,
               chars[vis])

        # star on top
        pulse = 0.8 + 0.2 * per(t, 6)
        cv.glow(TX, TOP, 7, GOLD, 0.5 * pulse)
        c, r = int(TX * cv.sx), int(TOP * cv.sy)
        star = ["\\ | /", " \\|/ ", "--*--", " /|\\ ", "/ | \\"] if per(t, 12) > 0.3 else \
               [" \\|/ ", "--*--", " /|\\ "]
        cv.sprite(c, r - len(star) // 2, star, {"*": np.array([1.5, 1.4, 1.1])}, GOLD * pulse * 1.2)

        # presents
        for (px, pw, ph, box, ribbon) in ((TX - 13, 9, 7, RED, GOLD), (TX + 7, 8, 6, GREEN, RED),
                                          (TX + 15, 6, 5, BLUE, SNOW), (TX - 4, 5, 4, GOLD, GREEN)):
            py = BASE + 6
            m = (cv.X >= px) & (cv.X < px + pw) & (cv.Y >= py - ph) & (cv.Y < py)
            cv.rgb[m] = box * 0.75
            cv.ch[m] = ord("#")
            cv.line(px + pw / 2, py - ph, px + pw / 2, py - 0.1, ribbon, "|")
            cv.line(px, py - ph / 2, px + pw - 0.1, py - ph / 2, ribbon, "=")
            cv.put(px + pw / 2, py - ph - 1, ribbon, "8")

    # ------------------------------------------------------------------ snow (3D depth layers)
    def flakes(self, cv, t, cam):
        s = self.snow
        y = (s["y"] + s["laps"] * DH * t / LOOP) % DH
        x = (s["x"] + s["amp"] * np.sin(TAU * s["sw"] * t / LOOP + s["p"]) + cam * (0.3 + s["z"] * 1.2)) % DW
        z = s["z"]
        b = (0.35 + 0.75 * z)[:, None] * SNOW
        chars = np.where(z > 0.72, ord("*"), np.where(z > 0.35, ord("+"), ord(".")))
        order = np.argsort(z)
        cv.put(x[order], y[order], b[order], chars[order])
        near = np.nonzero(z > 0.85)[0]
        for j in near:
            cv.glow(x[j], y[j], 1.8, SNOW, 0.10)

    # ------------------------------------------------------------------ caption
    def caption(self, cv, t):
        msg = "*  M E R R Y   C H R I S T M A S  *"
        if cv.W < len(msg) + 4:
            msg = "MERRY CHRISTMAS"
        r = cv.H - 2
        c = (cv.W - len(msg)) // 2 + int(cv.W * 0.12)
        step = int(t * 4)

        def colour(i, ch):
            base = XMAS[(i // 2 + step) % 3]
            return base * (1.25 if ch == "*" else 1.0)
        cv.text(c, r, msg, colour)


# ----------------------------------------------------------------------------
# terminal playback
# ----------------------------------------------------------------------------
def to_ansi(codes, cols):
    out = ["\x1b[H"]
    q = (cols // 4) * 4                         # fewer colour switches
    for r in range(codes.shape[0]):
        row_c, row_q = codes[r].tolist(), q[r].tolist()
        last = None
        parts = []
        for c, ch in enumerate(row_c):
            if ch == 32:
                parts.append(" ")
                continue
            col = row_q[c]
            if col != last:
                parts.append("\x1b[38;2;%d;%d;%dm" % (col[0], col[1], col[2]))
                last = col
            parts.append(chr(ch))
        out.append("".join(parts))
        out.append("\x1b[0m\n" if r < codes.shape[0] - 1 else "\x1b[0m")
    return "".join(out)


def play(args):
    if os.name == "nt":
        os.system("")                            # enable ANSI escapes on Windows consoles
    size = shutil.get_terminal_size((160, 64))
    cols = args.cols or min(size.columns, int((size.lines - 1) / (DH / DW / 2)))
    rows = int(round(cols * DH / DW / 2))
    cols, rows = max(cols, 40), max(rows, 16)
    cv, scene = Canvas(cols, rows), Scene()
    out = sys.stdout
    out.write("\x1b[?1049h\x1b[?25l\x1b[2J")
    start = time.perf_counter()
    frame_dt = 1.0 / args.fps
    try:
        while True:
            t0 = time.perf_counter()
            t = (t0 - start) % LOOP
            scene.render(cv, t, text=not args.no_text)
            out.write(to_ansi(*cv.resolve()))
            out.flush()
            time.sleep(max(0.0, frame_dt - (time.perf_counter() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        out.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        out.flush()


# ----------------------------------------------------------------------------
# image / video export
# ----------------------------------------------------------------------------
def load_font(size):
    from PIL import ImageFont
    for name in ("consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc", "LiberationMono-Regular.ttf",
                 "cour.ttf", "Courier New.ttf", "/System/Library/Fonts/Menlo.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


class Rasterizer:
    """Turns (codes, colours) into an RGB image using a pre-rendered glyph atlas."""

    def __init__(self, font_size):
        from PIL import Image, ImageDraw
        font = load_font(font_size)
        asc, desc = font.getmetrics()
        self.cw = max(1, int(round(font.getlength("M"))))
        self.chh = asc + desc
        atlas = np.zeros((128, self.chh, self.cw), np.float32)
        for code in range(33, 127):
            img = Image.new("L", (self.cw, self.chh), 0)
            ImageDraw.Draw(img).text((0, 0), chr(code), fill=255, font=font)
            atlas[code] = np.asarray(img, np.float32) / 255.0
        self.atlas = atlas
        self.bg = np.array([7, 8, 13], np.float32)

    def grid_for(self, cols):
        return cols, int(round(cols * DH / DW * self.cw / self.chh))

    def image(self, codes, cols):
        H, W = codes.shape
        m = self.atlas[np.clip(codes, 0, 127)]                  # H,W,ch,cw
        col = cols.astype(np.float32)[:, :, None, None, :]
        # each cell is a "pixel": a dim tile of its colour with the glyph on top
        tile = self.bg + col * 0.22
        px = tile + m[..., None] * (col - tile)
        px = px.transpose(0, 2, 1, 3, 4).reshape(H * self.chh, W * self.cw, 3)
        px = px[: px.shape[0] // 2 * 2, : px.shape[1] // 2 * 2]   # even size for h264
        return px.astype(np.uint8)


def find_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def export(args):
    from PIL import Image
    ras = Rasterizer(args.font_size)
    cols, rows = ras.grid_for(args.cols or 180)
    cv, scene = Canvas(cols, rows), Scene()

    def frame(t):
        scene.render(cv, t, text=not args.no_text)
        return ras.image(*cv.resolve())

    if args.png:
        Image.fromarray(frame(args.at % LOOP)).save(args.png)
        print("wrote", args.png)
        return

    path = args.export
    fps = args.fps
    n = int(round(LOOP * fps))
    first = frame(0.0)
    h, w = first.shape[:2]
    print(f"rendering {n} frames, {cols}x{rows} characters -> {w}x{h}px @ {fps} fps")
    if path.lower().endswith(".gif"):
        frames = []
        for i in range(n):
            img = Image.fromarray(frame(i / fps)).quantize(colors=args.colors, method=Image.Quantize.MEDIANCUT)
            frames.append(img)
            print(f"\r  frame {i + 1}/{n}", end="", flush=True)
        frames[0].save(path, save_all=True, append_images=frames[1:], loop=0,
                       duration=int(round(1000 / fps)), disposal=1)
    else:
        ff = find_ffmpeg()
        if not ff:
            sys.exit("ffmpeg not found. Install it (or `pip install imageio-ffmpeg`), "
                     "or export a .gif instead.")
        cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "libx264",
               "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "slow", path]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        for i in range(n):
            proc.stdin.write(frame(i / fps).tobytes())
            print(f"\r  frame {i + 1}/{n}", end="", flush=True)
        proc.stdin.close()
        proc.wait()
    print("\nwrote", path)


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Christmas ferris wheel in 3D ASCII pixels")
    ap.add_argument("--cols", type=int, default=0, help="width in characters (default: fit terminal / 180 for export)")
    ap.add_argument("--fps", type=int, default=20)
    ap.add_argument("--no-text", action="store_true", help="hide the MERRY CHRISTMAS caption")
    ap.add_argument("--export", metavar="FILE", help="render the seamless loop to .mp4 or .gif")
    ap.add_argument("--png", metavar="FILE", help="render a single frame to a PNG")
    ap.add_argument("--at", type=float, default=6.0, help="time (s) of the --png frame")
    ap.add_argument("--font-size", type=int, default=12, help="glyph size for exported images")
    ap.add_argument("--colors", type=int, default=128, help="palette size for .gif export (fewer = smaller file)")
    args = ap.parse_args()
    if args.export or args.png:
        export(args)
    else:
        play(args)


if __name__ == "__main__":
    main()
