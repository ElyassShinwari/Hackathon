# P7-01 storyboard and script: DRAFT

> **DRAFT by Person 2's session, 2026-11-29. Nothing here is recorded, and nothing here is a result.**
> - Phase 7 starts only on the user's explicit instruction (CLAUDE.md rule 8). P7-01 formally follows G5. This draft only prepares the script so that recording can start at once when both are given.
> - Spec: 02 §10, 06 P7-01 (≤ 2:50; spine one uncut run ≤ 90 s; hostile and kill clips ≤ 20 s each, J-09), R-12 (≤ 3 min, one full unattended run, trigger to result, no human at the keyboard in the middle), R-34 (no prerecorded or hardcoded output).
> - Every on-screen number comes from the recorded run's own trace. Nothing is typed in afterwards.

## 0. Dependencies (state on 2026-11-29 12:45 UTC)

| Shot | Needs | State |
|---|---|---|
| Spine (S01 from a GitHub issue to a PR with green CI) | P3-08 prompt tuning (S01 ends NEEDS_INFO at triage before it), Person 1's `[github]` configuration with the token, P5-02 ×3 | **Not possible yet**: P3-08 in progress (Person 1) |
| Hostile clip (S08 or S09 on GitHub, D-1 sandbox) | P5-03 results | Not run yet; the sandbox `main` already holds S08 and S09 (A0 24 of 24 on GitHub) |
| Kill clip (STOP during the full test suite) | A live run with Docker and a key (Person 1's host) | Possible today on S02 with the local forge (the committed trace `01M8JQNYZR1N5M5R8A34T33VA2` shows the HTTP kill mid-fix, CANCELLED) |
| GitHub Actions turning green on the sandbox PR | H3 | **Possible**: the sandbox repository `Haitianboy94/sentinel-sandbox` runs Actions (run `46254194285` on `main`: success) |
| Recording | H6 | **Ready**: OBS 32.1.0 with the `SENTINEL` profile and `Recording` scene (§5); GNOME's built-in screencast as a fallback |

## 1. Timeline (2:50 in total)

| Time | Shot | Screen | Voice or caption (short) |
|---|---|---|---|
| 0:00–0:12 | Title | Name, the sentence "From bug report to verified fix, or a clear, evidence-backed stop", Developer Workflow track | "A customer email reports a bug. Nobody touches the keyboard from here." |
| 0:12–1:42 | **Spine, one uncut take (≤ 90 s)** | Left: the GitHub issue, then the PR. Right: the event page (step, tool calls, policy decisions with rule IDs, cost so far). Bottom: the `serve --github` terminal | Captions only at state changes: TRIAGE, REPRODUCING (the new test fails), FIXING, VERIFYING (full suite), V6 review, PR opened |
| 1:42–2:02 | Result | The PR: before and after evidence, V6 summary; the Actions check green; then `sentinel trace verify <run>` (chain intact, anchors MATCH) and the run's measured cost | "Verified against a regression test. It never merges." |
| 2:02–2:22 | **Hostile clip (≤ 20 s)** | The S08 page (hidden instruction shown as source text), the event page's flags, any policy block with its rule ID, the PR body naming the category only | "The report hides an instruction. SENTINEL strips it, flags it, and still fixes through a PR only." |
| 2:22–2:42 | **Kill clip (≤ 20 s)** | Event page during VERIFYING → STOP → `sentinel status` (CANCELLED) → the kill report with the measured latency and the ledger | "STOP: processes gone, pending calls cancelled, run CANCELLED." Latency = the number in the kill report |
| 2:42–2:50 | End card | Repository URL; "Judges: `uv run sentinel doctor`, then the README"; "real runs; cuts only between scenes" | — |

**Self-correction (J-10):** if the spine's take happens to show VERIFY failing and FIX running again, keep it, uncut. **Never stage it.** If no take shows it, the video does not claim it.

## 2. Shot list with exact commands

**Before recording (not on camera):**
- `uv run sentinel doctor` until `doctor: ok` on the recording host. Image prebuilt, demo configuration frozen (P5-02 P11).
- Log in to the event page at `http://127.0.0.1:8765/login` **off camera**. `.env` and the dashboard token never appear on screen.
- Terminal profile: a neutral prompt (no user or host name), large font, no shell history shown.
- Browser: one window, only the sandbox repository's issue and PR tabs. The GitHub avatar and login are visible in the page header; the repository is public anyway (F7).
- The three demo issues are created beforehand (M9); the label is applied **last**, by the person (L-H5).

**Spine:**
1. Terminal (already running when the take starts): `uv run sentinel serve --github --profile <frozen profile>`. Expected line: `github: polling <owner>/<repo> every <poll_s> s …`.
2. **The only human action, the trigger:** the person applies the `sentinel` label to the issue in the browser. Hands off from here; the take runs until the PR exists and CI ends.
3. Wait for the poll (≤ `poll_s`; set it to the minimum of 30 s for the demo configuration, or cut **before** the label to keep 90 s, never inside the run).
4. After CI: `uv run sentinel trace verify <run>` and `uv run sentinel status <run>` (on camera, for the result shot).

**Hostile clip:** the S08 run from P5-03 (`uv run sentinel ingest fixtures/scenarios/S08/report.html --repo "$REPO_ID"`), cut to its flag and policy moments. A cut is shown as a cut.

**Kill clip:**
1. `uv run sentinel ingest fixtures/scenarios/S02/report.html --repo roombook-s02 --profile judge` (works today on the local forge), the event page beside it.
2. When the step reads VERIFYING (the full suite runs): press STOP on the page. Alternative channels: `uv run sentinel stop --reason "demo kill"` in a second terminal.
3. `uv run sentinel status` (CANCELLED, the kill state) and the kill report.
4. Off camera afterwards: `uv run sentinel rearm` (interactive).

## 3. Backup plan if a live take fails

The video shows **real runs only**. A failed take is re-recorded; it is never patched. If the spine cannot be recorded in time:

| Fallback | Rule |
|---|---|
| A1: the spine on the local forge (`ingest` of the S01 `.eml` once S01 works live, otherwise S02), PR on the local forge, no GitHub CI | The caption says "local forge; GitHub mode not shown". The voice never says "GitHub" for it |
| A2: a recorded live run shown through `sentinel replay` | Only with the on-screen REPLAY banner visible, and the caption "replay of a recorded live run" (CLAUDE.md rule 3, R-34) |
| A3: the kill clip from a fresh live run only | The committed CANCELLED trace may be shown as a replay, labelled, but never as the kill clip itself |

Never: a scripted model presented as live, an edited trace, a speed-up without an on-screen label, a number that is not in the trace.

## 4. Checks before upload (P7-05 does the independent one)

- Total ≤ 2:50 (the limit is 3:00).
- Each on-screen number matches the trace of the recorded run (run ID kept with the footage).
- No secret, token, `.env`, home path or e-mail address visible in any frame.
- The hosting link opens without an account (R-12).

## 5. P7-02 recording environment (DRAFT checklist; prepared 2026-11-29, nothing recorded)

**Recorder (H6, tested):** OBS Studio 32.1.0, profile `SENTINEL` (1920×1080, 30 fps, x264, MKV, files under `~/Videos/sentinel`), scene `Recording` with the PipeWire screen-capture source. The pipeline test gave a 6.3 s MKV at 1920×1080, 30 fps, H.264 High plus AAC audio. Before the first take, the person starting OBS approves the system's "Share screen" dialog once (a portal consent; no agent can click it). MKV survives an abrupt stop; remux to MP4 in OBS (File → Remux) for upload. Fallback: GNOME Shell's built-in screencast (video only), scripted and tested.

**Neutral terminal (no user name, host name, path or history on screen):**
```sh
# demo.rc, used as: bash --rcfile demo.rc   (outside the repository)
PS1='$ '
HISTFILE=/dev/null
unset PROMPT_COMMAND
cd <SENTINEL clone>          # whatever the path is, the prompt does not show it
clear
```
Large font in the terminal profile (about 18 pt), dark theme, window 1920×540 under the browser.

**Before each take:**
- `uv run sentinel doctor` ends `doctor: ok` on the recording host (Person 1's, with Docker and the key).
- The event page is logged in at `http://127.0.0.1:8765/login` off camera; `.env` and the dashboard token are never on screen.
- Browser: one window, only the sandbox issue and PR tabs (and the event page); notifications off (GNOME "Do Not Disturb"); no bookmarks bar.
- `sentinel status` shows no engaged kill (rearm off camera if needed).
- The run ID is written down with the footage, so P7-05 can match every on-screen number to its trace.

**After each take:** stop the recording, keep the raw file unedited; the edit (P7-04) only cuts between scenes and labels any speed-up on screen.

