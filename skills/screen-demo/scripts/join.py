#!/usr/bin/env python3
"""Joins rendered takes into one video with short crossfades: the takes share the wallpaper and the
window's place, so a fade reads as switching apps (Safari to Terminal and back).

  join.py out.mp4 a.mp4 b.mp4 [c.mp4 ...] [--fade 0.4]
"""
import argparse
import subprocess

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("takes", nargs="+")
ap.add_argument("--fade", type=float, default=0.4)
args = ap.parse_args()


def duration(path):
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", path])
    return float(out)


cmd = ["ffmpeg", "-y", "-loglevel", "error"]
for t in args.takes:
    cmd += ["-i", t]
if len(args.takes) == 1:
    cmd += ["-c", "copy", args.out]
else:
    parts, prev, offset = [], "[0:v]", 0.0
    for i, t in enumerate(args.takes[1:], 1):
        offset += duration(args.takes[i - 1]) - args.fade
        label = f"[v{i}]"
        parts.append(f"{prev}[{i}:v]xfade=transition=fade:duration={args.fade}:offset={offset:.3f}{label}")
        prev = label
    cmd += ["-filter_complex", ";".join(parts), "-map", prev, "-c:v", "libx264", "-preset", "slow",
            "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", args.out]
subprocess.run(cmd, check=True)
print(f"{args.out}: {duration(args.out):.1f}s")
