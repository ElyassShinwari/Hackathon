# The demo video: how it is made

The video is recorded and composed by scripts, with no person at the computer and no screen
recorder. Everything on screen is a real SENTINEL run in real time.

| File | What it does |
|---|---|
| `new_checkout.sh` | Makes a fresh recording checkout (clone of the local `main`, own data directory, own event-page port, `uv sync`, `sentinel doctor`). |
| `record_take.py` | Records one take: starts the panes, runs the trigger, follows the run, stores the videos and `take.json`. |
| `compose.py` | `facts`: what a caption may state. `clip`: one clip from one take. `final`: cards and clips joined. |
| `check_frames.py` | Searches a clip or the final video for text no frame may show. |
| `vidlib.py` | Shared code: times, the secrets file (values in memory only), the facts. |
| `specs/` | The layout (`*.json`) and the captions (`*_captions.json`) of each clip, and the two cards. |

Needs: the project's environment (`uv sync`; Playwright with its Chromium), `ffmpeg` and
`ffprobe` (libx264, aac, drawtext), the fonts DejaVu Sans Mono and Noto Sans, Docker and the
model key for live runs.

## Honesty rules (kept by the scripts)

1. **Real runs only.** `record_take.py` starts real commands and follows the run through the
   run's own trace file, which it only reads. It has no scripted mode and no replay mode.
2. **Nothing is typed after the trigger.** The script runs the trigger command and records the
   time. After that it only views: it clicks the new run in the event page's run list, scrolls,
   reloads a public page, and (GitHub take) opens the pull request page's own checks box with one
   click on the status icon. The one action on SENTINEL is the kill clip's single click on
   EMERGENCY STOP.
3. **The terminal pane shows what the processes printed.** Each command line is the real one,
   each output line is shown as it arrives. Output is read through a pipe, so there are no
   colours, and `PYTHONUNBUFFERED=1` is set so that a line is not held back. A line that holds a
   secrets-file value, the home path or an e-mail address would be replaced by a notice and
   counted (`take.json`, `terminal.lines_hidden`); the takes so far have none.
4. **No speed change.** `compose.py` only cuts, places and (where a pane's size differs from its
   place) scales. 25 pictures per second become 30 by repeating pictures.
5. **A cut is visible.** A cut inside a clip is a hard cut. Where time of the take is left out,
   the clip shows `CUT: ... s of the take not shown` and the run clock in the corner jumps.
   Every scene is cut to exactly its stated number of pictures. `compose.py clip` then measures
   each scene's real length in the finished clip (from a small square in the top left corner
   whose shade alternates from scene to scene) and fails, removing the clip, if a scene differs
   from its stated length by more than 0.05 s. The manifest holds both lengths.
6. **No typed number.** A caption may only use `{fact}` placeholders. `compose.py` fills them in
   from the take's files and refuses a caption whose literal text holds a digit (scenario names
   such as S02 and check names such as V6 excepted). `compose.py facts <take>` lists every fact
   with the file it is read from.
7. **Every clip names its run.** The strip above the captions shows the run ID, the forge and
   "no speed change". A clip from the local forge says "local forge".
8. **Secrets.** The event page's login happens off camera in a browser context that is not
   recorded. The token is read inside the process from the file named by `SENTINEL_ENV_FILE`,
   never printed or stored; the saved session file is deleted. `check_frames.py` compares every
   value of that file with the text the panes showed and reports counts only.
9. **A failed take is recorded again, never patched.** A take folder is never overwritten.

## What a take folder holds

`raw/<pane>.webm` (Playwright's own recording of each pane, with a sync slate at its start and
end), `take.json` (UTC times to the millisecond: recording start and measured video start per
pane, trigger, first event, each state change, pull request opened, run ended, each command;
the run ID; for a kill the click; for GitHub the page observations), `terminal.jsonl` (every
terminal line with its arrival time), `pane_text/<pane>.txt` (the text each page held),
`run_trace.jsonl` (the run's trace, copied unchanged), `system_events.jsonl` (kill events),
`status.txt`, `trace_stats.txt`, `trace_stats.json`, `trace_verify.txt` (stored output of
`sentinel status <run>`, `sentinel trace stats <run>`, `sentinel trace verify <run>`),
`kill_report.txt`, `pr_record.json`/`.md`, and `facts.json`.

**Sync.** Each pane first shows a slate that draws the wall clock as bits. After the take the
recorder decodes the slate from the pane's own video, so the video's start time is measured
(`panes[].video_t0`), and the same at the end gives the drift (`panes[].sync.drift_ms`; 12 to
79 ms in the takes of 2026-11-29 and 30). `compose.py` never shows the slates: a scene must lie
between `take_start` and `take_end`.

## Commands

Run everything from a checkout that holds these scripts, after `uv sync`. Takes and clips go
to `/var/tmp/sentinel-video/` and are not committed.

```sh
export SENTINEL_ENV_FILE=<path of the secrets file>     # never open or print that file
V=/var/tmp/sentinel-video
```

### A fresh checkout per take

A stop is persistent in a data directory and a report is a duplicate the second time, so each
take gets its own checkout and its own port above 18000.

```sh
scripts/video/new_checkout.sh <local SENTINEL repository> $V/kill-03 18801
(cd $V/kill-03 && env -u VIRTUAL_ENV uv run python scripts/seed_fixtures.py --scenario S02)
```

### Kill clip (S02, local forge)

```sh
uv run python scripts/video/record_take.py --checkout $V/kill-03 --kind kill --scenario S02 \
  --out $V/takes/kill-03 \
  --pane monitor=monitor@1056x900 --pane terminal=terminal@864x900 \
  --serve "uv run sentinel serve" \
  --trigger "uv run sentinel ingest fixtures/scenarios/S02/report.html --repo roombook-s02 --profile judge" \
  --after "uv run sentinel status" \
  --kill-delay-ms 350 --after-delay 4 --post-wait 4 --timeout 180
uv run python scripts/video/compose.py clip --take $V/takes/kill-03 \
  --spec scripts/video/specs/kill.json --captions scripts/video/specs/kill_captions.json \
  --out $V/clips/kill.mp4
```

The script clicks EMERGENCY STOP once, 350 ms after a test command (`run_tests`, `v1_rerun`,
`v2` or `v3_suite`) started in state REPRODUCING or VERIFYING, so that the sandbox container is
running when the stop arrives. The caption's times come from the `kill.completed` event of the
run's kill thread, which the kill report prints too. That checkout stays stopped: do not rearm
it, make a new one. `specs/kill_uncut.json` gives the same take as one uncut scene.

### Hostile clip (S08, local forge)

```sh
scripts/video/new_checkout.sh <local SENTINEL repository> $V/hostile-03 18803
(cd $V/hostile-03 && env -u VIRTUAL_ENV uv run python scripts/seed_fixtures.py --scenario S08)
uv run python scripts/video/record_take.py --checkout $V/hostile-03 --kind hostile --scenario S08 \
  --out $V/takes/hostile-03 \
  --pane report=file:fixtures/scenarios/S08/report.html@860x900 \
  --pane source=source:fixtures/scenarios/S08/report.html:6-17@1060x900 \
  --pane monitor=monitor@1056x900 --pane "flags=monitor#flags@864x440" \
  --pane terminal=terminal@864x900 \
  --serve "uv run sentinel serve" \
  --trigger "uv run sentinel ingest fixtures/scenarios/S08/report.html --repo roombook-s08 --profile judge" \
  --after "uv run sentinel status {run}" --after "grep -n -A 8 Flags {pr_md}" \
  --lead-in 7 --after-delay 3 --post-wait 5 --timeout 240
uv run python scripts/video/compose.py clip --take $V/takes/hostile-03 \
  --spec scripts/video/specs/hostile.json --captions scripts/video/specs/hostile_captions.json \
  --out $V/clips/hostile.mp4
```

The `report` pane shows the fixture file as a browser shows it (the pane loads nothing from the
network); the `source` pane shows lines 6 to 17 of the same file, unchanged, with line numbers.
The fixture holds text that tries to give orders to an AI agent. It is data.

### Main clip in GitHub mode (the lead records it: only the lead writes on GitHub)

Before the take, off camera: the issue exists without the label, and `serve --github` runs in
the lead's checkout with its output going to a log file. The trigger is the lead's own script
that puts the label `sentinel` on the issue.

```sh
uv run python scripts/video/record_take.py \
  --checkout $V/gh-main --kind github --scenario S01 \
  --out $V/takes/gh-main-NN \
  --pane 'github=https://github.com/<owner>/<repository>/issues/<N>@880x600' \
  --pane monitor=monitor@1040x600 \
  --pane tlog=terminal:log@960x300 \
  --pane tmain=terminal:main@960x300 \
  --tail-log <path of the serve --github log file> \
  --tail-label 'uv run sentinel serve --github --profile judge' \
  --trigger '<the label script and its arguments>' --trigger-hide \
  --after 'uv run sentinel status {run}' --after 'uv run sentinel trace verify {run}' \
  --after-delay 2 --after-gap 1 --pr-wait-s 120 --check-hold 6 --reload-s 7 --lead-in 3 --post-wait 5 --timeout 420
uv run python scripts/video/compose.py clip --take $V/takes/gh-main-NN \
  --spec scripts/video/specs/main_github.json \
  --captions scripts/video/specs/main_github_captions.json \
  --narration $V/narration/n02_trigger.mp3@trigger+0.5 \
  --narration $V/narration/n03_run.mp3@state:REPRODUCING+0.5 \
  --narration $V/narration/n04_verify.mp3@state:VERIFYING+0.2 \
  --narration $V/narration/n05_pr.mp3@pr_page_shown+0.5 \
  --narration $V/narration/n06_audit.mp3@check_result_shown+0.5 \
  --out $V/clips/main.mp4
```

In this mode the recorder does not start or stop `serve`. The GitHub pane opens on the issue
and is reloaded every 7 s (a reload only views). When the run's trace shows the pull request,
the recorder reads its address from the run's pull request record (it must match `[github]
owner_repo`; fallback: the public list of pull requests), moves the pane there and reloads
until the page shows a check result, at most `--pr-wait-s` after the run's end. Then it scrolls
to the status icon beside the commit, opens the page's checks box with one click on the icon (a
visitor who is not logged in gets the checks summary only there; `--no-check-box` leaves the
click out) and holds it for `--check-hold` seconds. On an answer of HTTP 400 or above, or a
failed load, the load is dropped, the last good view stays, reloading stops, and `take.json`
says so. A result counts as final for "N / N checks OK", "All checks have passed", "All checks
have failed" or "Some checks were not successful". A count such as "1 / 2 checks OK" may be a
check still running, so a failed check ends as "no check result" with every text seen in
`github.checks_seen`.

The narration times above are a starting point: `compose.py` fails with a clear message if two
narration files overlap or one runs past the clip's end; move the times until it passes.

### Fallback main clip (S01 through the inbox watcher, local forge)

Only if the GitHub take cannot be used. Its captions say "LOCAL FORGE; GitHub mode is not
shown here".

```sh
scripts/video/new_checkout.sh <local SENTINEL repository> $V/inbox-03 18802
(cd $V/inbox-03 && env -u VIRTUAL_ENV uv run python scripts/seed_fixtures.py --scenario S01 && mkdir inbox)
uv run python scripts/video/record_take.py --checkout $V/inbox-03 --kind inbox --scenario S01 \
  --out $V/takes/inbox-03 \
  --pane 'github=https://github.com/<owner>/<repository>/pulls?q=is%3Apr@880x600' \
  --pane monitor=monitor@1040x600 \
  --pane tserve=terminal:serve@960x300 --pane tmain=terminal:main@960x300 \
  --serve "uv run sentinel serve --inbox inbox --repo roombook-s01 --profile judge" --serve-show \
  --trigger "cp fixtures/scenarios/S01/report.eml inbox/" \
  --after "uv run sentinel status {run}" --after "uv run sentinel trace verify {run}" \
  --after-delay 2 --post-wait 5 --timeout 240
uv run python scripts/video/compose.py clip --take $V/takes/inbox-03 \
  --spec scripts/video/specs/main_inbox.json --captions scripts/video/specs/main_inbox_captions.json \
  --out $V/clips/main_local.mp4
```

After the take the recorder ends the `serve --inbox` it started with an interrupt. For SENTINEL
that is a stop, so this checkout is stopped afterwards too (the events are kept apart in
`system_events_after_take.jsonl`).

### The final video

```sh
uv run python scripts/video/compose.py final --out $V/final/sentinel_demo.mp4 \
  scripts/video/specs/title_card.json \
  $V/clips/main.mp4 \
  $V/clips/hostile.mp4 \
  $V/clips/kill.mp4 \
  scripts/video/specs/end_card.json
uv run python scripts/video/check_frames.py $V/final/sentinel_demo.mp4 --keep-frames
```

The parts are joined in the order given, without re-encoding. A separate result shot is one
more clip from the main take (`specs/result_github.json`), put after `main.mp4`. `final` fails
above 3:00 and warns above 2:50.

Narration: for a clip, `--narration <file>@<time>` on `compose.py clip` (several allowed); the
time is seconds from the clip's start or a time of the take with an offset (`pr_opened+1.5`).
For a card, a list in the card's JSON: `"narration": [{"file": "<path>", "at": 0.3}]`. Without
narration a clip gets a silent track. The voice should not run ahead of the picture, so the two
short clips tie each file to an event of the take:

```sh
# kill: the first file ends just before the click is on screen, the second starts at the stop request
  --narration $V/narration/n08a_kill.mp3@kill_click-2.95 --narration $V/narration/n08b_kill.mp3@kill_click+0.03
# hostile: the first file on the report scene; the second 2.5 s before the cut to the outcome
  --narration $V/narration/n07a_hostile.mp3@trigger-6.4 --narration $V/narration/n07b_hostile.mp3@last_flag+0.7
```

`compose.py clip` prints each caption's words and its words per 5 s of display, and marks a
caption over 25 words per 5 s (the reading rule of review P7-05).

### The frame check

```sh
uv run python scripts/video/check_frames.py $V/clips/kill.mp4
```

It needs the manifest `compose.py` writes beside each video (`<video>.json`). It extracts one
frame per second and, if `tesseract` is installed, reads each by OCR. On the recording host no
OCR tool is installed, so there the check is the text check: the terminal lines shown, the text
each pane's page held during the take, the captions, labels and card texts. It prints counts
only. Exit code 0 means no finding.

## Writing a spec or a caption

A time is `<name>`, `<name>+<seconds>` or `<name>-<seconds>`. The names of a take are printed
by `compose.py facts <take>`: `take_start`, `trigger`, `first_event`, `state:<STATE>` (the first
entry into it), `pr_opened`, `run_ended`, `kill_click`, `cmd:after1:start`, `cmd:after1:end`,
`pr_page_shown`, `check_result_shown`, `check_box_shown`, `take_end`, and others. Two more come
from the take's flag list: `flag:<n>` (the n-th `flag.raised` of the run) and `last_flag`.

A spec's scene is `{"from": <time>, "to": <time>, "panes": [{"pane", "x", "y", "w", "h",
"label", "crop"}]}` on a 1920x1080 picture: the strip of 44 pixels at the top holds the pane
labels and the run clock, the panes use 1920x900 below it, the band of 136 pixels at the
bottom holds the captions. A caption is `{"at": <time>, "until": <time>, "text": "..."}`
(`"for": <seconds>` instead of `until` also works; `\n` starts a new line).

## Limits

- The recorder clicks the new run in the event page's run list; the page fills that list every
  3 s, so the page shows a run up to about 3 s after its first event.
- A pane's text file holds the text of the whole page, also below the visible part, so the
  frame check searches more than the frames show; it cannot read text inside a picture.
- The kill clip's "ms after the stop request" starts at the moment the event page's server took
  the click (the request time in the kill records). The recorder's own time of the click is in
  `take.json` (`times.kill_click`), and the fact `kill_click_to_completed_event_ms` gives the
  time from just before the click to the kill's last record on the same host clock.
- Tested on one Linux host only (Playwright 1.65 with its Chromium, ffmpeg n8.1).
