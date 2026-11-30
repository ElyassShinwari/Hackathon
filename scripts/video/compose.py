# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Compose the demo video from recorded takes with ffmpeg (Phase 7).

    compose.py facts <take folder>
        Print every value a caption may state, with the file of the take it is read from.

    compose.py clip --take <take folder> --spec <clip spec .json> [--captions <captions .json>]
                    [--narration <audio file>@<time> ...] --out <clip .mp4>
        One clip from one take: the panes of the spec's scenes side by side, pane labels, a run
        clock, and captions burned in.

    compose.py final --out <video .mp4> <part> <part> ...
        The final video: the parts in the order given. A part is a clip (.mp4, made by `clip`)
        or a card (.json: a title card or an end card).

Rules this script keeps:
- No speed change anywhere. A pane's video is only cut (start, length), placed and, if its size
  differs from its place, scaled. 25 pictures per second become 30 by repeating pictures.
- A cut inside a clip is a hard cut. If time of the take is left out between two scenes, the
  clip says so on screen ("CUT: ... s not shown"), and the run clock jumps.
- A caption never holds a typed number. Its text may only use `{fact}` placeholders, filled in
  from the take's files (`vidlib.compute_facts`), and the literal text may not hold a digit
  (scenario names such as S02 and check names such as V6 excepted).
- 1920x1080, 30 fps, H.264 (yuv420p), AAC; a silent track when no narration is given.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vidlib  # noqa: E402

W, H, FPS = 1920, 1080, 30
BAR_H = 44            # the strip above the panes: pane labels and the run clock
BAND_Y, BAND_H = 944, 136   # the caption band
STRIP_H = 30          # the band's top strip: cut notices and what the pictures are
#: The scene marker: a small square in the top left corner whose shade alternates from scene to
#: scene (both shades are close to the background). `measure_scenes` reads it back from the
#: finished clip, so each scene's real length is measured in the output, not assumed.
MARK = 12
MARK_COLORS = ("0x0b0e14", "0x3a3e44")
MARK_LEVEL = 38       # between the two shades' grey values
#: A scene may differ from its stated length by at most this (one picture is 0.033 s).
SCENE_TOLERANCE_S = 0.05
#: The reading rule (review P7-05): a caption should not hold more words than this per 5 s.
WORDS_PER_5S = 25.0
BG = "0x0b0e14"
BAND = "0x141925"
FONT = "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"
FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
VIDEO_ARGS = ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
              "-r", str(FPS), "-g", str(FPS * 2), "-video_track_timescale", "15360"]
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]
MAX_TOTAL_S = 180.0
AIM_TOTAL_S = 170.0
#: Literal caption text may hold these, although they hold a digit: they are names, not numbers.
NAME_TOKEN_RE = re.compile(r"\bS[01]\d\b|\bV[1-6]\b")
PLACEHOLDER_RE = re.compile(r"\{([a-z0-9_]+)\}")


def fail(message: str) -> SystemExit:
    return SystemExit(f"compose: {message}")


def run(argv: list[str]) -> None:
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.splitlines()[-25:])
        raise fail(f"ffmpeg failed ({proc.returncode}):\n{tail}")


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
         str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        raise fail(f"cannot read the duration of {path}") from None


def probe_streams(path: Path) -> str:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_name,width,height,pix_fmt,r_frame_rate,sample_rate,channels,time_base",
         "-of", "json", str(path)], capture_output=True, text=True)
    streams = json.loads(out.stdout or "{}").get("streams", [])
    return json.dumps(streams, sort_keys=True)


# --- text -----------------------------------------------------------------------------------------


class Texts:
    """Every text drawn goes through a file (`textfile=`), so no escaping can change it."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.count = 0

    def file(self, text: str) -> str:
        self.count += 1
        path = self.folder / f"text{self.count:03d}.txt"
        path.write_text(text, encoding="utf-8")
        return str(path)


def drawtext(texts: Texts, text: str, *, x: str, y: str, size: int, color: str = "white",
             font: str = FONT, enable: str | None = None, expand: bool = False) -> str:
    parts = [f"fontfile={font}", f"textfile={texts.file(text)}", f"fontsize={size}",
             f"fontcolor={color}", f"x={x}", f"y={y}",
             f"expansion={'normal' if expand else 'none'}"]
    if enable:
        parts.append(f"enable='{enable}'")
    return "drawtext=" + ":".join(parts)


def fill_caption(text: str, facts: dict[str, dict[str, str]]) -> tuple[str, dict[str, Any]]:
    """Fill `{fact}` placeholders; refuse a typed number and an unknown fact."""
    literal = NAME_TOKEN_RE.sub("", PLACEHOLDER_RE.sub("", text))
    if re.search(r"\d", literal):
        raise fail(f"caption {text!r}: a number must come from a fact placeholder, never be typed")
    used: dict[str, Any] = {}

    def swap(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in facts:
            raise fail(f"caption {text!r}: no fact {name!r} in this take; it has: "
                       + ", ".join(sorted(facts)))
        used[name] = facts[name]
        return facts[name]["value"]

    return PLACEHOLDER_RE.sub(swap, text), used


# --- a clip ---------------------------------------------------------------------------------------


def measure_scenes(video: Path) -> list[float]:
    """The real length in seconds of each scene of a finished clip, read from the scene marker
    in every picture of the clip itself."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf",
         f"crop={MARK - 4}:{MARK - 4}:2:2,scale=1:1:flags=area,format=gray", "-f", "rawvideo",
         "-"], capture_output=True, check=True)
    lengths: list[float] = []
    previous, count = None, 0
    for value in proc.stdout:
        bright = value > MARK_LEVEL
        if previous is not None and bright != previous:
            lengths.append(count / FPS)
            count = 0
        previous = bright
        count += 1
    if count:
        lengths.append(count / FPS)
    return lengths


def words_per_5s(text: str, seconds: float) -> float:
    return len(text.split()) / seconds * 5 if seconds > 0 else float("inf")


def resolve_scenes(take: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    panes = {p["name"]: p for p in take["panes"]}
    start_ok = vidlib.resolve_time(take, "take_start")
    end_ok = vidlib.resolve_time(take, "take_end")
    scenes = []
    offset = 0.0
    for index, scene in enumerate(spec["scenes"]):
        begin = vidlib.resolve_time(take, scene["from"])
        end = vidlib.resolve_time(take, scene["to"])
        if begin < start_ok or end > end_ok or end <= begin:
            raise fail(f"scene {index + 1}: {scene['from']} .. {scene['to']} is not inside the "
                       f"take ({take['times']['take_start']} .. {take['times']['take_end']})")
        frames = round((end - begin).total_seconds() * FPS)
        length = frames / FPS
        placed = []
        for item in scene["panes"]:
            pane = panes.get(item["pane"])
            if pane is None or not pane.get("video") or not pane.get("video_t0"):
                raise fail(f"scene {index + 1}: pane {item['pane']!r} has no synced video")
            seek = (begin - vidlib.parse_iso(pane["video_t0"])).total_seconds()
            placed.append({**item, "seek": round(seek, 3), "video": pane["video"],
                           "src_w": pane["width"], "src_h": pane["height"]})
        scenes.append({"index": index, "from": vidlib.iso(begin), "to": vidlib.iso(end),
                       "begin": begin, "end": end, "length": length, "frames": frames,
                       "offset": offset,
                       "panes": placed, "note": scene.get("note")})
        offset += length
    return scenes


def clip_time(scenes: list[dict[str, Any]], moment: Any, what: str) -> float:
    """The time in the clip at which a moment of the take is on screen."""
    for scene in scenes:
        if scene["begin"] <= moment <= scene["end"]:
            return scene["offset"] + (moment - scene["begin"]).total_seconds()
    raise fail(f"{what}: {vidlib.iso(moment)} is not in any scene of the clip (it was cut away)")


def audio_plan(items: list[dict[str, Any]], total: float, to_clip_time: Any) -> list[dict[str, Any]]:
    """Check the narration files of one clip or card: none may overlap, none may run past the end."""
    plan = []
    for item in items:
        path = Path(item["file"])
        if not path.is_file():
            raise fail(f"narration file {path} not found")
        at = to_clip_time(item["at"])
        plan.append({"file": str(path), "at": round(at, 3), "duration": probe_duration(path)})
    plan.sort(key=lambda x: x["at"])
    for index, item in enumerate(plan):
        end = item["at"] + item["duration"]
        if item["at"] < 0:
            raise fail(f"narration {item['file']} starts before the clip")
        if end > total + 0.02:
            raise fail(f"narration {item['file']} runs past the end: it ends at {end:.2f} s, "
                       f"the clip is {total:.2f} s long")
        if index + 1 < len(plan) and end > plan[index + 1]["at"] + 0.02:
            raise fail(f"narration {item['file']} (until {end:.2f} s) overlaps "
                       f"{plan[index + 1]['file']} (from {plan[index + 1]['at']:.2f} s)")
    return plan


def audio_graph(plan: list[dict[str, Any]], first_input: int, total: float) -> tuple[list[str], str]:
    """ffmpeg inputs and the filter for the audio: silence, plus each narration at its time."""
    inputs: list[str] = []
    chains = [f"anullsrc=r=44100:cl=stereo,atrim=0:{total:.4f}[sil]"]
    labels = ["[sil]"]
    for index, item in enumerate(plan):
        inputs += ["-i", item["file"]]
        delay = int(round(item["at"] * 1000))
        chains.append(f"[{first_input + index}:a]aresample=44100,aformat=channel_layouts=stereo,"
                      f"adelay={delay}:all=1[n{index}]")
        labels.append(f"[n{index}]")
    if len(labels) == 1:
        chains.append("[sil]anull[a]")
    else:
        chains.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=first[a]")
    return inputs, ";".join(chains)


def parse_narration_args(values: list[str]) -> list[dict[str, Any]]:
    items = []
    for value in values:
        file, sep, at = value.rpartition("@")
        if not sep:
            raise fail(f"--narration {value!r}: use <file>@<seconds or event+offset>")
        items.append({"file": file, "at": at})
    return items


def cmd_clip(args: argparse.Namespace) -> None:
    take_dir = args.take.resolve()
    take = vidlib.load_take(take_dir)
    facts = vidlib.compute_facts(take_dir)
    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    captions = json.loads(args.captions.read_text(encoding="utf-8")) if args.captions else []
    scenes = resolve_scenes(take, spec)
    total = sum(s["length"] for s in scenes)
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    clock_from = spec.get("clock", "trigger")
    clock_zero = vidlib.resolve_time(take, clock_from) if clock_from else None
    clock_label = spec.get("clock_label", "after the trigger")

    with tempfile.TemporaryDirectory(prefix="sentinel-compose-") as tmp:
        texts = Texts(Path(tmp))
        inputs: list[str] = []
        chains: list[str] = []
        n_in = 0
        scene_labels = []
        cuts = []
        for scene in scenes:
            i = scene["index"]
            length = scene["length"]
            chains.append(f"color=c={BG}:s={W}x{H}:r={FPS}:d={length:.4f}[bg{i}]")
            last = f"[bg{i}]"
            draws = []
            for k, pane in enumerate(scene["panes"]):
                inputs += ["-ss", f"{pane['seek']:.3f}", "-t", f"{length + 0.2:.3f}",
                           "-i", str(take_dir / pane["video"])]
                steps = [f"fps={FPS}", "setpts=PTS-STARTPTS"]
                crop = pane.get("crop")
                src_w, src_h = pane["src_w"], pane["src_h"]
                if crop:
                    steps.append(f"crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]}")
                    src_w, src_h = crop[2], crop[3]
                if (src_w, src_h) != (pane["w"], pane["h"]):
                    steps.append(f"scale={pane['w']}:{pane['h']}:force_original_aspect_ratio="
                                 "decrease:flags=lanczos")
                    steps.append(f"pad={pane['w']}:{pane['h']}:(ow-iw)/2:(oh-ih)/2:color={BG}")
                chains.append(f"[{n_in}:v]" + ",".join(steps) + f"[p{i}_{k}]")
                chains.append(f"{last}[p{i}_{k}]overlay={pane['x']}:{pane['y']}:"
                              f"eof_action=repeat[o{i}_{k}]")
                last = f"[o{i}_{k}]"
                n_in += 1
                if pane.get("label"):
                    draws.append(drawtext(texts, pane["label"], x=str(pane["x"] + 12),
                                          y=str(pane["y"] - BAR_H + 10), size=22,
                                          color="0x9fb0c8", font=FONT_BOLD))
            if clock_zero is not None:
                off = (scene["begin"] - clock_zero).total_seconds()
                clock = ("T+%{eif:floor(t+(" + f"{off:.3f}" + ")):d}.%{eif:mod(floor((t+("
                         + f"{off:.3f}" + "))*10),10):d} s " + clock_label)
                draws.append(drawtext(texts, clock, x="w-tw-16", y="10", size=22,
                                      color="0xd6dbe5", font=FONT_MONO, expand=True,
                                      enable=f"gte(t+({off:.3f}),0)"))
                draws.append(drawtext(texts, "before the trigger", x="w-tw-16", y="10", size=22,
                                      color="0xd6dbe5", font=FONT_MONO,
                                      enable=f"lt(t+({off:.3f}),0)"))
            if i > 0:
                gap = (scene["begin"] - scenes[i - 1]["end"]).total_seconds()
                if abs(gap) > 0.05:
                    word = "not shown" if gap > 0 else "shown again"
                    cuts.append({"at": round(scene["offset"], 3), "gap_s": round(gap, 3),
                                 "text": f"CUT: {abs(gap):.1f} s of the take {word}"})
            if scene.get("note"):
                draws.append(drawtext(texts, scene["note"], x="(w-tw)/2", y="9", size=24,
                                      color="0xffd166", font=FONT_BOLD))
            # The scene is cut to exactly its stated number of pictures. Without this the
            # overlay runs as long as its longest input, and a pane's input is read a little
            # past the scene's end (so that it never ends early): every scene before a cut
            # came out about 0.2 s too long (review P7-05, C3).
            draws.append(f"drawbox=x=0:y=0:w={MARK}:h={MARK}:color={MARK_COLORS[i % 2]}:t=fill")
            draws.append(f"trim=end_frame={scene['frames']}")
            draws.append("setpts=PTS-STARTPTS")
            chains.append(f"{last}" + ",".join(draws) + f"[s{i}]")
            scene_labels.append(f"[s{i}]")
        chains.append("".join(scene_labels) + f"concat=n={len(scenes)}:v=1:a=0[cat]")

        # Captions, on the band below the panes.
        # The band below the panes. Its top strip holds, on the left, the notice of a cut for
        # the first seconds after it and, on the right, what the pictures are: a real run, its
        # ID, the forge, no speed change. The captions go below the strip.
        band = [f"drawbox=x=0:y={BAND_Y}:w={W}:h={BAND_H}:color={BAND}:t=fill"]
        for cut in cuts:
            band.append(drawtext(texts, cut["text"], x="16", y=str(BAND_Y + 6), size=21,
                                 color="0xffd166", font=FONT_BOLD,
                                 enable=f"between(t,{cut['at']:.3f},{cut['at'] + 3.0:.3f})"))
        tag = spec.get("tag")
        if tag is None:
            forge = "GitHub" if take.get("forge") == "github" else "local forge"
            tag = f"real run {take.get('run_id')} | {forge} | no speed change"
        if tag:
            band.append(drawtext(texts, tag, x="w-tw-16", y=str(BAND_Y + 8), size=18,
                                 color="0x8b96a8", font=FONT_MONO))
        shown = []
        for item in captions:
            text, used = fill_caption(item["text"], facts)
            start = clip_time(scenes, vidlib.resolve_time(take, item["at"]), f"caption {text!r}")
            if "until" in item:
                end = clip_time(scenes, vidlib.resolve_time(take, item["until"]),
                                f"caption {text!r} (until)")
            else:
                end = start + float(item.get("for", 4.0))
            end = min(end, total)
            lines = [line for part in text.split("\n")
                     for line in textwrap.wrap(part, width=int(item.get("wrap", 92)))]
            if len(lines) > 3:
                raise fail(f"caption {text!r}: too long ({len(lines)} lines)")
            size = 34 if len(lines) <= 2 else 26
            pitch = size + (12 if len(lines) <= 2 else 8)
            top = BAND_Y + STRIP_H + (BAND_H - STRIP_H - pitch * len(lines)) // 2 + 2
            for n, line in enumerate(lines):
                band.append(drawtext(texts, line, x="(w-tw)/2", y=str(top + n * pitch), size=size,
                                     font=FONT_BOLD,
                                     enable=f"between(t,{start:.3f},{end:.3f})"))
            shown.append({"at": round(start, 3), "until": round(end, 3), "text": text,
                          "words": len(text.split()),
                          "words_per_5s": round(words_per_5s(text, end - start), 1),
                          "facts": used})
        for a, b in zip(shown, shown[1:], strict=False):
            if b["at"] < a["until"] - 0.01:
                raise fail(f"captions overlap: {a['text']!r} and {b['text']!r}")
        chains.append("[cat]" + ",".join(band) + "[v]")

        narration = list(spec.get("narration", [])) + parse_narration_args(args.narration)

        def to_clip(at: Any) -> float:
            if isinstance(at, int | float) or re.fullmatch(r"\d+(\.\d+)?", str(at)):
                return float(at)
            return clip_time(scenes, vidlib.resolve_time(take, at), f"narration at {at!r}")

        plan = audio_plan(narration, total, to_clip)
        audio_inputs, audio_filter = audio_graph(plan, n_in, total)
        graph = ";".join(chains) + ";" + audio_filter
        argv = ["ffmpeg", "-v", "error", "-y", *inputs, *audio_inputs, "-filter_complex", graph,
                "-map", "[v]", "-map", "[a]", "-t", f"{total:.4f}", *VIDEO_ARGS, *AUDIO_ARGS,
                "-movflags", "+faststart", str(out)]
        run(argv)

    # Self-check: each scene's real length, measured in the clip that was just written.
    measured = measure_scenes(out)
    stated = [s["length"] for s in scenes]
    wrong = (len(measured) != len(stated)
             or any(abs(a - b) > SCENE_TOLERANCE_S for a, b in zip(measured, stated, strict=False)))
    if wrong:
        out.unlink(missing_ok=True)
        raise fail("scene lengths in the composed clip differ from the stated ones (clip "
                   f"removed): stated {[round(x, 3) for x in stated]}, "
                   f"measured {[round(x, 3) for x in measured]}")

    manifest = {
        "kind": "clip",
        "file": out.name,
        "duration_s": round(probe_duration(out), 3),
        "made": vidlib.iso(vidlib.utc_now()),
        "take": str(take_dir),
        "take_kind": take.get("kind"),
        "run_id": take.get("run_id"),
        "forge": take.get("forge"),
        "spec": str(args.spec),
        "captions_file": str(args.captions) if args.captions else None,
        "scenes": [{"from": s["from"], "to": s["to"], "length_s": round(s["length"], 3),
                    "measured_length_s": round(measured[s["index"]], 3),
                    "starts_at_s": round(s["offset"], 3),
                    "panes": [p["pane"] for p in s["panes"]],
                    "labels": [p["label"] for p in s["panes"] if p.get("label")]}
                   for s in scenes],
        "cuts_inside": cuts,
        "tag": tag,
        "captions": shown,
        "narration": plan,
        "speed": "1.0 (no speed change)",
    }
    out.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"clip: {out}  {manifest['duration_s']} s  run {manifest['run_id']}")
    for s in scenes:
        print(f"  scene {s['index'] + 1}: starts {s['offset']:6.2f}  stated {s['length']:.3f} s  "
              f"measured {measured[s['index']]:.3f} s")
    for item in plan:
        print(f"  narration {Path(item['file']).name}: {item['at']:.2f} to "
              f"{item['at'] + item['duration']:.2f}")
    for item in shown:
        over = "  OVER THE READING RULE" if item["words_per_5s"] > WORDS_PER_5S else ""
        print(f"  {item['at']:6.2f}-{item['until']:6.2f}  {item['words']} words, "
              f"{item['words_per_5s']} per 5 s{over}  {item['text']}")


# --- cards and the final video --------------------------------------------------------------------


def render_card(card_path: Path, out: Path) -> dict[str, Any]:
    """A title card or an end card: lines of text on the background, nothing else."""
    card = json.loads(card_path.read_text(encoding="utf-8"))
    total = float(card["duration"])
    with tempfile.TemporaryDirectory(prefix="sentinel-card-") as tmp:
        texts = Texts(Path(tmp))
        sizes = [int(line.get("size", 40)) for line in card["lines"]]
        gaps = [int(line.get("gap", 24)) for line in card["lines"]]
        height = sum(sizes) + sum(gaps[:-1])
        y = (H - height) // 2
        draws = []
        for line, size, gap in zip(card["lines"], sizes, gaps, strict=True):
            draws.append(drawtext(texts, line["text"], x="(w-tw)/2", y=str(y), size=size,
                                  color=line.get("color", "white"),
                                  font=FONT_MONO if line.get("mono") else
                                  (FONT_BOLD if line.get("bold") else FONT)))
            y += size + gap
        plan = audio_plan(list(card.get("narration", [])), total, float)
        audio_inputs, audio_filter = audio_graph(plan, 0, total)
        graph = (f"color=c={BG}:s={W}x{H}:r={FPS}:d={total:.4f}," + ",".join(draws) + "[v];"
                 + audio_filter)
        run(["ffmpeg", "-v", "error", "-y", *audio_inputs, "-filter_complex", graph,
             "-map", "[v]", "-map", "[a]", "-t", f"{total:.4f}", *VIDEO_ARGS, *AUDIO_ARGS,
             "-movflags", "+faststart", str(out)])
    return {"kind": "card", "source": str(card_path), "file": str(out),
            "texts": [line["text"] for line in card["lines"]], "narration": plan}


def cmd_final(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = out.parent / (out.stem + ".parts")
    work.mkdir(exist_ok=True)
    parts = []
    for index, part in enumerate(args.parts, start=1):
        path = Path(part).resolve()
        if not path.is_file():
            raise fail(f"part {part} not found")
        if path.suffix == ".json":
            info = render_card(path, work / f"{index:02d}_{path.stem}.mp4")
        elif path.suffix == ".mp4":
            manifest = path.with_suffix(".json")
            info = {"kind": "clip", "file": str(path)}
            if manifest.is_file():
                data = json.loads(manifest.read_text(encoding="utf-8"))
                info.update({"take": data.get("take"), "run_id": data.get("run_id"),
                             "captions": [c["text"] for c in data.get("captions", [])]})
            else:
                info["warning"] = "no manifest beside the clip: not made by `compose.py clip`?"
        else:
            raise fail(f"part {part}: a clip (.mp4) or a card (.json)")
        info["duration_s"] = round(probe_duration(Path(info["file"])), 3)
        parts.append(info)
    shapes = {probe_streams(Path(p["file"])) for p in parts}
    if len(shapes) != 1:
        raise fail("the parts do not share one format; make every clip with `compose.py clip`")
    listing = work / "parts.txt"
    listing.write_text("".join(f"file {shlex.quote(p['file'])}\n" for p in parts),
                       encoding="utf-8")
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-c", "copy", "-movflags", "+faststart", str(out)])
    total = probe_duration(out)
    expected = sum(p["duration_s"] for p in parts)
    start = 0.0
    for part in parts:
        part["starts_at_s"] = round(start, 3)
        start += part["duration_s"]
    manifest = {"kind": "final", "file": out.name, "duration_s": round(total, 3),
                "sum_of_parts_s": round(expected, 3), "made": vidlib.iso(vidlib.utc_now()),
                "parts": parts, "speed": "1.0 (no speed change)"}
    out.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"final: {out}  {total:.2f} s (sum of parts {expected:.2f} s)")
    for part in parts:
        print(f"  {part['starts_at_s']:7.2f}  {part['duration_s']:6.2f} s  {part['kind']}  "
              f"{Path(part['file']).name}")
    if abs(total - expected) > 0.5:
        raise fail(f"the final video is {total:.2f} s but its parts add up to {expected:.2f} s")
    if total > MAX_TOTAL_S:
        raise fail(f"the video is {total:.1f} s: over the limit of {MAX_TOTAL_S:.0f} s")
    if total > AIM_TOTAL_S:
        print(f"WARNING: {total:.1f} s is over our aim of {AIM_TOTAL_S:.0f} s")


def cmd_facts(args: argparse.Namespace) -> None:
    facts = vidlib.compute_facts(args.take.resolve())
    width = max((len(name) for name in facts), default=0)
    for name, fact in facts.items():
        print(f"{name:<{width}}  {fact['value']}    <- {fact['source']}")
    take = vidlib.load_take(args.take.resolve())
    print("\ntimes a spec or a caption may name:")
    for name, value in take["times"].items():
        print(f"  {name:<24} {value}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("facts", help="print the facts and times of a take")
    p.add_argument("take", type=Path)
    p.set_defaults(func=cmd_facts)
    p = sub.add_parser("clip", help="compose one clip from one take")
    p.add_argument("--take", type=Path, required=True)
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--captions", type=Path, default=None)
    p.add_argument("--narration", action="append", default=[], metavar="FILE@AT",
                   help="an audio file and its start: seconds from the clip's start, or a time "
                        "of the take such as pr_opened+1.5")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_clip)
    p = sub.add_parser("final", help="join cards and clips into the final video")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("parts", nargs="+", help="clips (.mp4) and cards (.json), in order")
    p.set_defaults(func=cmd_final)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
