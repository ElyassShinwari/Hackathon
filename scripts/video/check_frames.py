# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Check a clip or the final video for text that no frame may show (Phase 7).

    check_frames.py <clip or final video .mp4> [--frames <folder>] [--keep-frames]

Forbidden: the home path, any value of the secrets file (compared by value inside this
process, never printed), and an e-mail address.

What is checked:
1. One frame per second is extracted from the video. If the OCR tool `tesseract` is installed,
   each frame is read by OCR and searched. If it is not, this is said in the output, and the
   frames are only extracted (for a person to look at).
2. In both cases the text the panes showed is searched: every line fed to the terminal pane
   (`terminal.jsonl`), every line of text each pane's page held during the take
   (`pane_text/<pane>.txt`, sampled once a second; it holds more than the frames show, because
   it includes text below the visible part of a page), and the captions, labels and card
   texts in the video's manifest. For a final video the takes of all its clips are searched.

The report gives counts only: never the text that matched. Exit code 0 means no finding.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vidlib  # noqa: E402

KINDS = ("env_value", "home_path", "email")


def extract_frames(video: Path, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf", "fps=1",
         str(folder / "frame_%04d.png")], check=True)
    return sorted(folder.glob("frame_*.png"))


def ocr(frame: Path) -> str:
    proc = subprocess.run(["tesseract", str(frame), "stdout", "--psm", "11"],
                          capture_output=True, text=True)
    return proc.stdout


def manifest_of(video: Path) -> dict[str, Any]:
    path = video.with_suffix(".json")
    if not path.is_file():
        raise SystemExit(f"{path} not found: the video was not made by compose.py")
    return json.loads(path.read_text(encoding="utf-8"))


def clip_sources(manifest: dict[str, Any]) -> tuple[list[tuple[str, list[str]]], list[Path]]:
    """(named lists of text lines, take folders) of a clip's or a final video's manifest."""
    texts: list[tuple[str, list[str]]] = []
    takes: list[Path] = []
    if manifest.get("kind") == "final":
        for index, part in enumerate(manifest.get("parts", []), start=1):
            name = f"part {index} ({part.get('kind')})"
            texts.append((f"{name}: card texts and captions",
                          [str(x) for x in part.get("texts", []) + part.get("captions", [])]))
            sub = Path(part["file"]).with_suffix(".json")
            if part.get("kind") == "clip" and sub.is_file():
                more_texts, more_takes = clip_sources(json.loads(sub.read_text(encoding="utf-8")))
                texts += [(f"{name}: {label}", lines) for label, lines in more_texts]
                takes += more_takes
        return texts, takes
    labels = [label for scene in manifest.get("scenes", []) for label in scene.get("labels", [])]
    texts.append(("captions, labels and tag", labels + [c["text"] for c in manifest.get("captions", [])]
                  + [str(manifest.get("tag") or "")]
                  + [c.get("text", "") for c in manifest.get("cuts_inside", [])]))
    take_dir = Path(manifest["take"])
    takes.append(take_dir)
    used = {pane for scene in manifest.get("scenes", []) for pane in scene.get("panes", [])}
    take = vidlib.load_take(take_dir)
    kinds = {p["name"]: p["kind"] for p in take.get("panes", [])}
    if any(kinds.get(name) == "terminal" for name in used):
        lines = [item["text"] for item in vidlib.read_jsonl(take_dir / "terminal.jsonl")
                 if item.get("show")]
        texts.append((f"take {take_dir.name}: terminal lines shown", lines))
    for name in sorted(used):
        path = take_dir / "pane_text" / f"{name}.txt"
        if path.is_file():
            texts.append((f"take {take_dir.name}: text of pane {name}",
                          path.read_text(encoding="utf-8").splitlines()))
        else:
            texts.append((f"take {take_dir.name}: text of pane {name} (MISSING)", []))
    return texts, takes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("video", type=Path)
    parser.add_argument("--frames", type=Path, default=None,
                        help="where the frames go (default: a temporary folder)")
    parser.add_argument("--keep-frames", action="store_true",
                        help="keep the frames in <video>.frames/ for a person to look at")
    args = parser.parse_args()
    video = args.video.resolve()
    manifest = manifest_of(video)
    texts, takes = clip_sources(manifest)

    # Every secrets file that a take's checkout would have used, plus the one named now.
    secrets: dict[str, str] = {}
    for index, take_dir in enumerate(takes):
        checkout = Path(vidlib.load_take(take_dir).get("checkout", ""))
        for key, value in vidlib.env_values(checkout if checkout.is_dir() else None).items():
            secrets[f"{index}:{key}"] = value
    forbidden = vidlib.Forbidden(secrets)
    print(f"video: {video.name}  kind: {manifest.get('kind')}  "
          f"duration: {manifest.get('duration_s')} s")
    print(f"secrets-file values compared (by value, never shown): {forbidden.secret_count}")
    if forbidden.secret_count == 0:
        print("WARNING: no secrets-file value could be read: set SENTINEL_ENV_FILE")

    total = dict.fromkeys(KINDS, 0)
    for label, lines in texts:
        counts = forbidden.counts(lines)
        for kind in KINDS:
            total[kind] += counts[kind]
        print(f"text  {label}: {len(lines)} lines; " + ", ".join(
            f"{kind} {counts[kind]}" for kind in KINDS))

    keep = args.keep_frames or args.frames is not None
    folder = args.frames or (video.with_suffix(".frames") if keep else
                             Path(tempfile.mkdtemp(prefix="sentinel-frames-")))
    frames = extract_frames(video, folder)
    if shutil.which("tesseract"):
        counts = dict.fromkeys(KINDS, 0)
        for frame in frames:
            for kind in forbidden.kinds(ocr(frame)):
                counts[kind] += 1
                total[kind] += 1
        print(f"OCR   {len(frames)} frames (one per second) read with tesseract; frames with "
              + ", ".join(f"{kind} {counts[kind]}" for kind in KINDS))
    else:
        print(f"OCR   not done: no OCR tool (tesseract) on this host. {len(frames)} frames (one "
              "per second) were extracted" + (f" to {folder}" if keep else " and removed")
              + "; the text check above stands in for it")
    if not keep:
        shutil.rmtree(folder, ignore_errors=True)

    print("result: " + ", ".join(f"{kind} {total[kind]}" for kind in KINDS))
    if any(total.values()):
        print("frame check: FINDINGS (counts only; look at the sources named above)")
        raise SystemExit(1)
    print("frame check: ok")


if __name__ == "__main__":
    main()
