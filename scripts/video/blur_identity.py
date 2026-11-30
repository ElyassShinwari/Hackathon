# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
# ruff: noqa  (a one-off record of how the published file was made; kept as it was run)
"""Blurs one GitHub account name and its profile picture in the finished demo video (2026-11-30).

Run on the finished, reviewed file, at the account owner's request. Picture only: every pixel
outside the blurred boxes is the decoded source frame (re-encoded once, x264 CRF 15); the audio
stream is copied. The boxes are found by template matching against crops of the source file's own
frames (frame numbers in T), followed while the page scrolls, and logged per frame.

    python scripts/video/blur_identity.py SOURCE.mp4 OUT.mp4 LOG.json

Needs opencv-python-headless and numpy (not project dependencies; a scratch environment was used).
The frame numbers and boxes below fit one file only: sha256 c915e49d...ebd37.
"""
import sys, json, subprocess, cv2, numpy as np
SRC, DST, LOG = sys.argv[1], sys.argv[2], sys.argv[3]
W, H, FPS = 1920, 1080, 30
PANE = (0, 44, 880, 644)        # GitHub pane x1,y1,x2,y2
TERM = (0, 660, 958, 942)       # terminal 1
FIRST, LAST = 330, 3722         # main clip frames [FIRST, LAST)
# name: (template frame, box, search area, threshold)
T = {"A": (600, (21,118,110,138), PANE), "C": (2900, (114,356,210,378), PANE),
     "D": (2900, (95,467,192,488), PANE), "E": (2900, (22,455,66,499), PANE),
     "F": (3600, (112,71,194,91), PANE), "G": (3505, (84,330,126,358), PANE),
     "B": (600, (153,673,263,693), TERM)}
EXTRA = {3485: [(598, 364, 628, 394, "P")]}   # the small picture in the sidebar, on screen for one frame of the scroll
gray = lambda im: cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
def grab(path, numbers):
    cap = cv2.VideoCapture(path); out = {}; n = 0
    while len(out) < len(numbers):
        ok, f = cap.read()
        if not ok: break
        if n in numbers: out[n] = f
        n += 1
    return out
SRC_FRAMES = grab(SRC, {v[0] for v in T.values()})
tpl = {}
for k, (fn, (x1,y1,x2,y2), area) in T.items():
    g = gray(SRC_FRAMES[fn])[y1:y2, x1:x2]
    w = x2 - x1
    parts = [("full", 0, w, 0.90)]
    if k not in ("E", "G"):
        parts += [("left", 0, w*6//10, 0.93), ("right", w*4//10, w, 0.93)]
    tpl[k] = [(name, g[:, a:b].copy(), a, thr) for name, a, b, thr in parts]

def find(frame_gray):
    rects = []
    for k, (fn, (x1,y1,x2,y2), (ax1,ay1,ax2,ay2)) in T.items():
        area = frame_gray[ay1:ay2, ax1:ax2]
        w, h = x2-x1, y2-y1
        for name, t, off, thr in tpl[k]:
            r = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
            ys, xs = np.where(r >= thr)
            for y, x in zip(ys, xs):
                bx, by = ax1 + int(x) - off, ay1 + int(y)
                if k == "G":    # the template is the timeline icon beside the small picture; blur the picture only
                    rects.append((bx + 32, by, bx + 50, by + h, k))
                else:
                    rects.append((bx, by, bx + w, by + h, k))
    return rects

def shift(prev_gray, cur_gray):
    """Vertical scroll of the GitHub pane between two frames, or None."""
    x1, y1, x2, y2 = PANE
    best = None
    for sy in (y1+330, y1+200, y1+450):
        strip = prev_gray[sy:sy+110, 90:570]
        if strip.std() < 12: continue
        r = cv2.matchTemplate(cur_gray[y1:y2, 90:570], strip, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx > 0.9 and (best is None or mx > best[0]): best = (mx, y1 + loc[1] - sy)
    return None if best is None else best[1]

def blur(frame, rect):
    x1, y1, x2, y2, k = rect
    area = TERM if k == "B" else PANE
    p = 4
    x1, y1, x2, y2 = max(area[0], x1-p), max(area[1], y1-p), min(area[2], x2+p), min(area[3], y2+p)
    if x2 - x1 < 2 or y2 - y1 < 2: return
    roi = frame[y1:y2, x1:x2]
    small = cv2.resize(roi, (max(2, (x2-x1)//14), max(1, (y2-y1)//14)), interpolation=cv2.INTER_AREA)
    big = cv2.resize(small, (x2-x1, y2-y1), interpolation=cv2.INTER_LINEAR)
    frame[y1:y2, x1:x2] = cv2.GaussianBlur(big, (0, 0), 5)

dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", SRC, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-itsoffset", "0.022982", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                        "-i", SRC, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "slow", "-crf", "15",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", DST], stdin=subprocess.PIPE)
log = {}; prev_gray = None; rects = []; carried = []; i = 0
while True:
    buf = dec.stdout.read(W*H*3)
    if len(buf) < W*H*3: break
    frame = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
    if FIRST <= i < LAST:
        g = gray(frame)
        if prev_gray is None or np.count_nonzero(cv2.absdiff(g[44:942, 0:958], prev_gray[44:942, 0:958]) > 10) > 40:
            found = find(g)
            dy = shift(prev_gray, g) if prev_gray is not None else None
            if dy:   # the page scrolled: keep the last boxes at their moved place as well
                carried = [(a, b+dy, c, d+dy, k) for a, b, c, d, k in rects + carried if k in "ACDE"]   # F is a fixed bar, G is found in every frame
                carried = [r for r in carried if r[3] > PANE[1] and r[1] < PANE[3]]
            elif dy is None:
                carried = []
            rects = found
        fixed = [T["B"][1] + ("B",)]            # the terminal line never moves in this clip
        allr = rects + carried + fixed + EXTRA.get(i, [])
        for r in allr: blur(frame, r)
        log[i] = sorted({(r[4], r[0], r[1]) for r in allr})
        prev_gray = g
    enc.stdin.write(frame.tobytes()); i += 1
enc.stdin.close(); enc.wait(); dec.wait()
# compact log: runs of frames with the same boxes
runs = []; last = None
for f in sorted(log):
    if log[f] != last: runs.append([f, f, log[f]]); last = log[f]
    else: runs[-1][1] = f
json.dump({"frames": i, "runs": runs}, open(LOG, "w"))
print("frames", i, "runs", len(runs))
for a, b, r in runs: print(a, b, [f"{k}@{x},{y}" for k, x, y in r])
