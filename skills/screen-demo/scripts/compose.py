#!/usr/bin/env python3
"""Composites a recorder.mjs take into a Screen Studio-style video: gradient wallpaper, Safari
window, macOS cursor with click pulses, spring-eased camera zooms, fast-forwarded waits.

  compose.py <take> out.mp4 [--size 2560x1440] [--fps 60] [--wallpaper img] [--accent '#2563eb']
  compose.py <take> f.png --still 12.5   one frame at output time 12.5 s
  compose.py <take> s.jpg --sheet 2      contact sheet, one frame every 2 s
"""
import argparse
import bisect
import json
import math
import subprocess

import cv2
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("take")
ap.add_argument("out")
ap.add_argument("--size", default="2560x1440")
ap.add_argument("--fps", type=int, default=60)
ap.add_argument("--still", type=float, metavar="T")
ap.add_argument("--sheet", type=float, metavar="STEP")
ap.add_argument("--wallpaper", help="image instead of the generated gradient")
ap.add_argument("--accent", default="#2563eb", help="click ring colour")
ap.add_argument("--cursor", type=float, default=1.2, help="cursor size")
args = ap.parse_args()
OW, OH = map(int, args.size.split("x"))

tl = json.load(open(f"{args.take}/timeline.json"))
A = f"{args.take}/assets"
K = 2  # recorded px per CSS px
L = tl["layout"]
SW, SH = L["scene"]
VW, VH = tl["view"]["width"], tl["view"]["height"]
CX0, CY0 = L["window"][0], L["window"][1] + L["toolbar"]  # page origin in the scene, CSS px


def bgr(hex_):
    h = hex_.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (4, 2, 0)], np.float32) / 255


def gradient(w, h):
    """Soft mesh gradient, deep blue to violet, dithered so it never bands."""
    gw, gh = 420, round(420 * h / w)
    v, u = np.mgrid[0:gh, 0:gw].astype(np.float32)
    u, v = u / gw, v / gh
    img = bgr("#101a63") * (1 - v[..., None]) + bgr("#2a0e54") * v[..., None]
    for color, cx, cy, sigma, a in [
        ("#2f66ff", 0.22, 0.28, 0.34, 0.95),
        ("#7c4dff", 0.78, 0.78, 0.36, 0.85),
        ("#19c6e6", 0.05, 0.98, 0.26, 0.55),
        ("#ee8ff5", 0.98, 0.08, 0.24, 0.55),
        ("#4f8cff", 0.62, 0.18, 0.22, 0.45),
    ]:
        m = (a * np.exp(-(((u - cx) * w / h) ** 2 + (v - cy) ** 2) / (2 * sigma**2)))[..., None]
        img = img * (1 - m) + bgr(color) * m
    img = cv2.GaussianBlur(cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC), (0, 0), 6)
    noise = np.random.default_rng(7).normal(0, 1.2, img.shape)
    return np.clip(img * 255 + noise, 0, 255).astype(np.uint8)


def cover(img, w, h):
    s = max(w / img.shape[1], h / img.shape[0])
    img = cv2.resize(img, (math.ceil(img.shape[1] * s), math.ceil(img.shape[0] * s)), interpolation=cv2.INTER_AREA)
    y, x = (img.shape[0] - h) // 2, (img.shape[1] - w) // 2
    return img[y:y + h, x:x + w]


def rgba(path):
    im = cv2.imread(path, cv2.IMREAD_UNCHANGED).astype(np.float32) / 255
    return im[..., :3], im[..., 3:4]


def over(dst, rgb, a):
    return dst * (1 - a) + rgb * a


# Static layers: wallpaper, then window shadow and chrome under the page; the hairline border over it.
wall = cover(cv2.imread(args.wallpaper), SW * K, SH * K) if args.wallpaper else gradient(SW * K, SH * K)
base = wall.astype(np.float32) / 255
for name in ("shadow", "chrome"):
    base = over(base, *rgba(f"{A}/{name}.png"))
base = (base * 255 + 0.5).astype(np.uint8)
b_rgb, b_a = rgba(f"{A}/border.png")
bx0, by0 = L["window"][0] * K - 2, L["window"][1] * K - 2
bx1, by1 = (L["window"][0] + VW) * K + 2, (CY0 + VH) * K + 2
BORDER = [(slice(by0, by1), slice(bx0, bx0 + 8)), (slice(by0, by1), slice(bx1 - 8, bx1)),
          (slice(by0, by0 + 8), slice(bx0, bx1)), (slice(by1 - 8, by1), slice(bx0, bx1))]

# The page, with the window's rounded bottom corners.
fx0, fy0, fw, fh, r = CX0 * K, CY0 * K, VW * K, VH * K, L["radius"] * K
yy, xx = np.mgrid[0:r, 0:r].astype(np.float32) + 0.5
corner = np.clip(r - np.hypot(r - xx, yy), 0, 1)[..., None]
CORNERS = [
    (slice(fy0 + fh - r, fy0 + fh), slice(fx0, fx0 + r), corner, slice(fh - r, fh), slice(0, r)),
    (slice(fy0 + fh - r, fy0 + fh), slice(fx0 + fw - r, fx0 + fw), corner[:, ::-1], slice(fh - r, fh), slice(fw - r, fw)),
]

cur_img = cv2.imread(f"{A}/cursor.png", cv2.IMREAD_UNCHANGED).astype(np.float32) / 255
CUR_BOX, CUR_TIP = (32, 40), (7, 5)  # CSS px
_cur = {}


def cursor_sprite(scale):
    key = round(scale, 2)
    if key not in _cur:
        size = (round(CUR_BOX[0] * key * K), round(CUR_BOX[1] * key * K))
        im = cv2.resize(cur_img, size, interpolation=cv2.INTER_AREA)
        _cur[key] = (im[..., :3], im[..., 3:4])
    return _cur[key]


def paste(dst, rgb, a, x, y):
    h, w = a.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(dst.shape[1], x + w), min(dst.shape[0], y + h)
    if x1 > x0 and y1 > y0:
        sub = dst[y0:y1, x0:x1].astype(np.float32) / 255
        mix = over(sub, rgb[y0 - y:y1 - y, x0 - x:x1 - x], a[y0 - y:y1 - y, x0 - x:x1 - x])
        dst[y0:y1, x0:x1] = (mix * 255 + 0.5).astype(np.uint8)


# --- time: output seconds <-> recorded seconds, through the fast-forward spans ---------------
T0, T1 = tl["marks"]["start"], tl["marks"]["end"]
bps = [(T0, 0.0)]  # (source, output) breakpoints
for a, b, speed in sorted(tl["speed"]):
    a, b = max(a, bps[-1][0]), min(b, T1)
    if b > a:
        bps.append((a, bps[-1][1] + a - bps[-1][0]))
        bps.append((b, bps[-1][1] + (b - a) / speed))
bps.append((T1, bps[-1][1] + T1 - bps[-1][0]))
DUR = bps[-1][1]


def mapped(t, src):
    """Recorded -> output time (src=True), or output -> recorded."""
    i, j = (0, 1) if src else (1, 0)
    for p, q in zip(bps, bps[1:]):
        if t <= q[i]:
            return p[j] + (q[j] - p[j]) * ((t - p[i]) / (q[i] - p[i]) if q[i] > p[i] else 0)
    return bps[-1][j]


# --- recorded frames and cursor ---------------------------------------------------------------
frames = sorted(tl["frames"])
ftimes = [f[0] for f in frames]
_frame = {"i": None}


def frame_at(ts):
    i = max(0, bisect.bisect_right(ftimes, ts) - 1)
    if _frame["i"] != i:
        img = cv2.imread(f"{args.take}/{frames[i][1]}")
        if img.shape[:2] != (fh, fw):
            img = cv2.resize(img, (fw, fh), interpolation=cv2.INTER_CUBIC)
        _frame.update(i=i, img=img)
    return _frame["img"]


mouse = tl["mouse"]
mtimes = [m[0] for m in mouse]


def mouse_at(ts):
    i = bisect.bisect_right(mtimes, ts)
    if i == 0 or i >= len(mouse):
        m = mouse[0 if i == 0 else -1]
        return m[1], m[2]
    (t0, x0, y0), (t1, x1, y1) = mouse[i - 1], mouse[i]
    p = (ts - t0) / (t1 - t0) if t1 > t0 else 1
    return x0 + (x1 - x0) * p, y0 + (y1 - y0) * p


shown = sorted(tl.get("cursor", []))  # (time, visible): hidden while typing
stimes = [c[0] for c in shown]


def cursor_shown(ts):
    i = bisect.bisect_right(stimes, ts)
    return i == 0 or shown[i - 1][1]


def smoother(p):
    p = max(0.0, min(1.0, p))
    return p * p * p * (p * (p * 6 - 15) + 10)


def click_state(ts):
    """Cursor scale (dips on a click) and click-ring progress, or None."""
    scale, ring = 1.0, None
    for c in tl["clicks"]:
        d = ts - c[0]
        if -0.1 <= d <= 0.3:
            k = (d + 0.1) / 0.1 if d < 0 else 1 - d / 0.3
            scale = min(scale, 1 - 0.2 * math.sin(max(0, min(1, k)) * math.pi / 2))
        if 0 <= d <= 0.5:
            ring = d / 0.5
    return scale, ring


# --- camera: a critically damped spring chasing the latest target, in output time ------------
def clamp_cam(z, x, y):
    hw, hh = SW / (2 * z), SH / (2 * z)
    return z, min(max(x, hw), SW - hw), min(max(y, hh), SH - hh)


def goal_of(z, cx, cy):
    return (1.0, SW / 2, SH / 2) if z <= 1.0001 else clamp_cam(z, CX0 + cx, CY0 + cy)


targets = sorted((mapped(t, True), dur, goal_of(z, cx, cy)) for t, z, cx, cy, dur in tl["camera"])
N = int(DUR * args.fps) + 2
CAM = np.zeros((N, 3))  # per output frame: log zoom, centre x, centre y
x = np.array([0.0, SW / 2, SH / 2])
v, goal, omega, k = np.zeros(3), x.copy(), 7.0, 0
SUB = 8
dt = 1 / (args.fps * SUB)
for i in range(N):
    for j in range(SUB):
        while k < len(targets) and targets[k][0] <= (i * SUB + j) * dt:
            _, dur, (z, gx, gy) = targets[k]
            goal, omega, k = np.array([math.log(z), gx, gy]), 6.5 / max(dur, 0.2), k + 1
        v += (omega * omega * (goal - x) - 2 * omega * v) * dt
        x += v * dt
    CAM[i] = x


# --- render ------------------------------------------------------------------------------------
RING = bgr(args.accent)


def render(t):
    ts = mapped(t, False)
    scene = base.copy()
    img = frame_at(ts)
    scene[fy0:fy0 + fh, fx0:fx0 + fw] = img
    for dy, dx, m, sy, sx in CORNERS:
        scene[dy, dx] = (base[dy, dx] * (1 - m) + img[sy, sx] * m + 0.5).astype(np.uint8)
    for ys, xs in BORDER:
        scene[ys, xs] = (over(scene[ys, xs].astype(np.float32) / 255, b_rgb[ys, xs], b_a[ys, xs]) * 255 + 0.5).astype(np.uint8)

    mx, my = mouse_at(ts)
    px, py = (CX0 + mx) * K, (CY0 + my) * K
    scale, ring = click_state(ts)
    visible = cursor_shown(ts)
    if ring is not None and visible:
        rad = (7 + 20 * smoother(ring)) * K * args.cursor
        pad = int(rad + 6)
        x0, y0 = int(px) - pad, int(py) - pad
        mask = np.zeros((2 * pad, 2 * pad), np.uint8)
        cv2.circle(mask, (int((px - x0) * 16), int((py - y0) * 16)), int(rad * 16), 255,
                   thickness=max(1, int(2.2 * K)), lineType=cv2.LINE_AA, shift=4)
        alpha = (mask.astype(np.float32) / 255 * 0.32 * (1 - ring))[..., None]
        paste(scene, np.broadcast_to(RING, (2 * pad, 2 * pad, 3)), alpha, x0, y0)
    s = args.cursor * scale
    if visible:
        paste(scene, *cursor_sprite(s), int(round(px - CUR_TIP[0] * s * K)), int(round(py - CUR_TIP[1] * s * K)))

    lz, cx, cy = CAM[min(N - 1, max(0, round(t * args.fps)))]
    z, cx, cy = clamp_cam(math.exp(lz), cx, cy)
    if abs(z - 1) < 1e-3:
        return cv2.resize(scene, (OW, OH), interpolation=cv2.INTER_AREA)
    w = SW * K / z
    sc = OW / w
    M = np.array([[sc, 0, -(cx * K - w / 2) * sc], [0, sc, -(cy * K - SH * K / z / 2) * sc]], np.float32)
    if sc >= 0.999:
        return cv2.warpAffine(scene, M, (OW, OH), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    big = cv2.warpAffine(scene, M * 2, (OW * 2, OH * 2), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return cv2.resize(big, (OW, OH), interpolation=cv2.INTER_AREA)  # supersampled: thin text stays clean


if args.still is not None:
    cv2.imwrite(args.out, render(args.still))
    print(f"{args.out}: {args.still:.1f}s of {DUR:.1f}s")
elif args.sheet:
    tw, th = 640, round(640 * OH / OW)
    tiles = []
    for i in range(int(DUR / args.sheet) + 1):
        t = i * args.sheet
        im = cv2.resize(render(t), (tw, th), interpolation=cv2.INTER_AREA)
        for color, width in (((0, 0, 0), 5), ((255, 255, 255), 2)):
            cv2.putText(im, f"{t:.1f}s", (12, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, width, cv2.LINE_AA)
        tiles.append(im)
    tiles += [np.zeros_like(tiles[0])] * (-len(tiles) % 4)
    cv2.imwrite(args.out, np.vstack([np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]))
    print(f"{args.out}: {len(tiles)} tiles, {DUR:.1f}s")
else:
    n = int(DUR * args.fps)
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{OW}x{OH}",
         "-r", str(args.fps), "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "16",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", args.out],
        stdin=subprocess.PIPE,
    )
    for i in range(n):
        ff.stdin.write(render(i / args.fps).tobytes())
        if i % (args.fps * 10) == 0:
            print(f"{i / args.fps:.0f}/{DUR:.0f}s", flush=True)
    ff.stdin.close()
    if ff.wait():
        raise SystemExit("ffmpeg failed")
    print(f"{args.out}: {n / args.fps:.1f}s at {OW}x{OH}@{args.fps}")
