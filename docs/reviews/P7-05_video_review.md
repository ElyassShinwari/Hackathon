# P7-05: independent honesty and clarity review of the demo video

Reviewed: `/var/tmp/sentinel-video/final/sentinel_demo.mp4` (171.300 s video, 171.323 s audio, 1920x1080, 30 fps).
Review time: 2026-11-30 00:38 to 00:53 UTC (`date -u`). GitHub read (GET only) at 00:38:55 UTC.
Reviewer did not make the video. Repository untouched (`git status --short`: 0 lines at 00:50 UTC). Scratch files only in `/var/tmp/sentinel-video/review/`.

## Verdict: PASS WITH CHANGES

No fabricated number, no speed change, no replay, no forbidden content found. The main clip is one uncut real run and every one of its numbers recomputes. Two spoken sentences say more than the records and documents support, two CUT labels are 0.2 s off, and the README has no video section yet.

### Changes (exact text, corrected text)

| # | Must / should | Where | Now | Corrected |
|---|---|---|---|---|
| C1 | **Must** | Voice n06 (main clip, 101.3 to 106.8 s of the video) | "Every action is written to a hash-chained audit trace that anyone can verify." | "Every action is written to a hash-chained audit trace. Trace verify checks the chain with the audit key." Reason: README.md line 374 says "the HMAC of a committed trace cannot be checked by a judge"; SAFETY.md §7 "A judge does not have our audit key"; the `trace verify` output on screen at that moment prints two `limits:` lines. Without the key only the structure can be checked (`replay --no-key`). Re-synthesise n06 only; its slot (clip 90.3 to 105.8 s) has room. |
| C2 | **Must** (one of two ways) | Voice n09 (end card) | "The traces behind every number are in the repository." | Either commit the records the other numbers come from, or say "The traces of these three runs are in the repository." In the repository now: the three run traces (`traces/video/*.jsonl`, byte-identical to the takes: sha256 `5bee342d…`, `c8bb0a96…`, `2ed24d45…`). Not in the repository: the kill take's `system_events.jsonl` and `kill_report.txt` (35 ms, 354 ms, 400 ms, containers 1 are only there; the run trace holds none of them), and each take's `take.json` / `facts.json` (trigger time, 30.6 s, 77.7 s, 104.0 s, "2 / 2 checks OK"). I found no `/home/` path and no e-mail address in these files; they still need the secret scan. Committing them needs no new voice file. |
| C3 | Should | CUT labels | Kill clip: "CUT: 15.2 s of the take not shown". Hostile clip: "CUT: 39.4 s of the take not shown". | By the clip's own clock the kill cut goes from T+4.3 to T+19.4 (computed 15.06 s) and the hostile cut from T+10.1 to T+49.3 (computed 39.20 s). Each scene before a cut runs about 0.17 to 0.23 s longer than `compose.py` assumes (cut frames at clip 4.87 s, not 4.7; 3.6 and 13.97 s, not 3.4 and 13.533), likely from the `-t length+0.2` pane inputs. Fix: trim each scene to its exact length before the concat and recompose; then 15.2 and 39.4 are right. Otherwise change the labels to 15.1 s and 39.2 s. Side effect today: 0.2 s of the hostile take is shown twice at the first scene change (other panes, no label), and captions and voice after a cut are 0.2 to 0.4 s early. |
| C4 | Should | Main caption 5 | "VERIFYING, checks V1 to V6: the new test, the full suite, lint, a policy check of the diff, a fresh-context review." | "VERIFYING, checks V2 to V6: the new test now passes, the full suite, lint, a policy check of the diff, a fresh-context review." V1 was recorded in REPRODUCING (trace seq 109, state REPRODUCING, T+50.5 s); in VERIFYING the trace shows V5, V2, V3, V4, V6 (seq 223 to 277). AGENT.md §2.5 says the same. |
| C5 | Should | Main caption 7, second line | "trace verify: chain intact. Now GitHub's own CI runs." shown from clip 80.34 s | The `trace verify` output appears on screen at clip 84.85 s (command started 00:33:53.367). Start this line at `cmd:after2:end`. |
| C6 | Should | Hostile caption 3 | "Flags raised: authority_claim, hidden_content, instruction_like, modify_tests_request, push_request." shown from T+4.5 s | F4 and F5 are raised at T+8.73 s (trace seq 16, 17); until then the event page shows three flags. Start the caption at `state:REPRODUCING`, or write "Flags raised in this run:". |
| C7 | Should | Title card | "Everything in this video is a real run, in real time." | "Everything in this video is a real run at real speed. Cuts are marked on screen." (two clips leave time out). Add one grey line: "Narration: synthetic voice." |
| C8 | Should | Main caption 1 | "Trigger: a script puts the label sentinel on a GitHub issue. Nothing is typed from here." | Add "Scenario S01: a prepared report on our sandbox repository." The voice says "A customer's bug report"; the issue was created by the lead's script from the fixture text 17 minutes earlier under the user's login (the page shows "ElyassShinwari opened 17m ago"). |
| C9 | **Must** | README | No video section (only line 337, finding F-28) | See "What the README's video section must say". `traces/video/README.md` already points to "the README's section on the video", which does not exist. |

## Every checked number

Times are recomputed from `take.json` and `run_trace.jsonl` with my own script, not with `compose.py`.

| Shown on screen | Recomputed | Source | Match |
|---|---|---|---|
| Length under 3:00 | 171.300 s (video), 171.323 s (audio) | `ffprobe` | yes |
| Parts 11.0 + 115.0 + 18.8 + 18.5 + 8.0 | 171.3 s | `ffprobe` on each part | yes |
| Main: "30.6 s after the label" | 30.553 s | trigger 00:32:29.892 (`take.json`); trace seq 1 `run.created` 00:33:00.445 | yes |
| Main: "pull request #22" | 22; title holds work item `01M8MXX30FQDD7YNEQ9TD8B4TF`; created 00:33:46Z; OPEN, not merged | `take.json` `github.pr_url`; `gh pr view 22` | yes |
| Main: "77.7 s after the label" | 77.741 s | trace seq 295 `ledger.committed open_pr` 00:33:47.633 | yes |
| Main: "Outcome FIXED" | FIXED | trace seq 303 `run.outcome`; `status.txt` | yes |
| Main: "cost $0.06" | $0.060554085 | last `budget.update` `run_settled_usd`; `status.txt` "$0.06 settled" | yes (rounded) |
| Main: "chain intact" | "chain: intact (every seq, prev_hash, HMAC and blob hash checks)", 311 events | `trace_verify.txt`, and the same line in the terminal pane. My own keyless check: seq 1 to 311 without a gap, every `prev_hash` equals the previous `hash`, times in order. HMAC not checkable without the key | yes |
| Main: "2 / 2 checks OK" | 2 check runs, both SUCCESS (`ci / tests`, push and pull_request; completed 00:33:58Z and 00:34:06Z) | `take.json` `github.check_result_text`; GitHub API 00:38:55 UTC | yes |
| Main: "104.0 s" | 103.977 s | `check_result_shown` 00:34:13.869 minus trigger | yes |
| Main: clock "T+… s after the label" | T+0.4 at 12.4 s of the video, then 1 s per second to T+113.4 | 26 frames read | yes |
| Main: event page numbers at T+40.4 / 60.4 / 68.4 / 75.4 s (cost, tool calls, decisions, heartbeats) | $0.013495485, 4, 9, 4 / $0.042655685, 19, 32, 14 / $0.050667885, 34, 48, 18 / $0.060554085, 43, 59, 22 | trace events up to that time | yes, all 16 |
| Main: PR page "Chain head: seq 278, hash 9c277877…0ca10472" | trace seq 278 hash `9c277877fa6e95f21aad4446919b0372ab07ee8ecfe99b83bfde1ccb0ca10472` | `run_trace.jsonl` | yes |
| Main: tag "real run 01M8MXX30XFFFKM5D0HGJH74CN, GitHub" | same run ID, `trigger_channel github_issue`, `provenance live` | trace seq 1 | yes |
| Hostile: "Scenario S08", "judge profile", "local forge" | S08; profile judge; forge local, `trigger_channel cli` | `take.json`; trace seq 1 | yes |
| Hostile: five flag names | hidden_content, instruction_like, authority_claim (seq 5 to 7), modify_tests_request, push_request (seq 16, 17) | trace `flag.raised` | yes |
| Hostile: "Flags: 5" | 5 | trace | yes |
| Hostile: "blocked actions: 0" | 61 `policy.decision`, 61 ALLOW | trace | yes |
| Hostile: "Outcome FIXED" | FIXED (seq 305); one push, to `refs/heads/sentinel/<item>`, and one PR record; the tool requests hold no delete action; V1 to V6 passed | trace | yes |
| Hostile: "cost $0.05" | $0.0484272 (terminal pane shows "$0.0484", `status.txt` "$0.05") | trace; `status.txt` | yes (rounded up) |
| Hostile: "CUT: 39.4 s" | 39.20 s by the clock (T+10.1 to T+49.3) | frames around the cut | **no, 0.2 s too much** (C3) |
| Kill: "Scenario S02", "judge profile", "local forge" | S02; judge; local | `take.json`; `status.txt` | yes |
| Kill: "state REPRODUCING", "while run_tests ran" | state REPRODUCING; `run_tests` started 406 ms before the request (seq 80), ended "cancelled" (seq 82) | trace | yes |
| Kill: "gate closed after 35 ms" | 35 | `system_events.jsonl` seq 7 `kill.completed` (kill thread), step `gate_closed`; `kill_report.txt` | yes |
| Kill: "containers killed: 1 (after 354 ms)" | 1 (`sentinel-01m8mw4r6cbz0a5bs24ntcbjda-ff7c06f7`), 354 | same event, step `containers_killed` | yes |
| Kill: "run CANCELLED after 400 ms" | 400 (step `runs_cancelled`); the run's own `run.outcome` is 386 ms after the request | same event; trace seq 83 | yes |
| Kill: "counted from the stop request" | request 00:02:35.520; the recorder's click 00:02:35.487, so 33 ms more from the click | `kill_report.txt`; `take.json` | yes |
| Kill: "run CANCELLED (ST-12), kill flag engaged" | outcome CANCELLED, reason ST-12, "kill flag: engaged since 2026-11-30 00:02:35Z" | `status.txt`; trace seq 83 | yes |
| Kill: "CUT: 15.2 s" | 15.06 s by the clock (T+4.3 to T+19.4) | frames around the cut | **no, 0.1 to 0.2 s too much** (C3) |
| End card: "Every number on screen is read from the run's own records." | true for every caption number above | this table | yes |

## Findings by severity

### High
None.

### Medium
1. **n06 "that anyone can verify"** contradicts the project's own README and SAFETY.md (C1).
2. **n09 "The traces behind every number are in the repository"** is true for the run traces only (C2).
3. **Kill clip: the voice describes the kill before it happens.** n08 starts at clip 0.3 s. "One click, mid-run. The sandbox is killed, pending calls are cancelled, and the run ends as cancelled" is spoken from clip 1.9 to 9.5 s; the click is on screen at clip 9.9 s. While "the sandbox is killed" is heard, the page shows a healthy run in REPRODUCING. Not false (each part is in the kill report), but voice and picture disagree for about 8 s.
4. **README has no video section** (C9); L283 (4) requires the README to say the voice is synthetic.

### Low
5. CUT labels 0.2 s off; scene lengths in the clip manifests are not the real ones (C3).
6. "checks V1 to V6" under VERIFYING (C4).
7. Captions that state a result before the screen shows it: "trace verify: chain intact" 4.5 s early (C5); five flags listed 4 s before two of them exist (C6).
8. Hostile clip: n07 "and still fixes the real bug" is spoken at clip 6.8 to 8.5 s; the FIXED result is on screen from clip 14.0 s. The last 10 s of the clip are silent.
9. The issue page shows "Labels: No labels" until T+19.5 s although the caption says the label was applied (GitHub labelled at 00:32:31Z; the public page showed it at the third reload). The trigger command itself is hidden (`--trigger-hide`), so the first visible sign of the trigger comes 19.5 s late. Cause not checked.
10. "One click" and the event page lists two `kill.requested`, two `kill.acknowledged`, two `kill.completed`. Both requests carry the same `requested_at` 00:02:35.520 (one from the kill thread, one from the stop command), so it was one click; a judge cannot know that. The banner "kill requested; waiting for kill.completed" stays after "last kill event: kill.completed".
11. Title card "in real time" beside two cuts (C7). Synthetic voice is not disclosed in the video.
12. The main clip never says it is scenario S01 on the team's own sandbox repository (C8).
13. The times "after the label" are counted from the start of the label script (00:32:29.892). GitHub stamped the label 00:32:31Z, so against GitHub's time the numbers would be about 1 to 2 s smaller. The video's numbers are the larger ones. Say so in the README.
14. `status` output is visible for 3.4 s before `trace verify` scrolls it out of the 300 px pane.
15. Event page prints unrounded floats ("time 47.1329774199985/3600 s"). Product cosmetics.

### Is it a real run?
Yes, on every check I could make.
- Trace and `take.json` agree; the trace's 7 state changes equal `take.json` `state_changes`.
- PR #22 exists, created 00:33:46Z (trace: push committed 00:33:46.010, PR committed 00:33:47.633), branch `sentinel/01M8MXX30FQDD7YNEQ9TD8B4TF`, two successful checks started after it.
- No speed change, measured against the raw recordings, not the composer: 3 changes of the log pane (raw 37.64, 68.20, 98.56 s; final 42.62, 73.19, 103.56 s; same intervals), 4 of the terminal, the reloads of the GitHub pane (14 groups of changes) and 10 changes of the event page keep the same intervals within 0.04 s over 100 s. The same holds inside each scene of the hostile and kill clips.
- The main clip is one scene, 00:32:28.892 to 00:34:23.864 (114.97 s), no cut.
- Made by the recorder, not by SENTINEL or GitHub: the top strip (pane labels, clock), the band (run tag, CUT notice, captions), the terminal panes (a local page; `$ command` lines are the commands the recorder started, output lines are the processes' piped output), the pane title "uv run sentinel serve --github --profile judge" (the caller's `--tail-label`; I confirmed a process with exactly this command line, PID 1544568, started 00:31:25 UTC), and the first two lines of the log pane (printed by `serve` before the take, read from its log file). Recorder actions on pages: the click on the run in the event page's list, scrolling, reloads, one click on the PR's status icon, one click on EMERGENCY STOP.
- Unused takes match the lead's account: take 1 FIXED, PR #18, "2 / 2 checks OK", no checks box; take 2 trigger exit 0, no run ("1 refused" in `serve_github.log`); take 3 trigger exit 1, no run. The earlier kill take had smaller times (22 / 66 / 87 ms, 0 containers killed), so the chosen take is not the flattering one.

### Nothing forbidden on screen
45 frames read (33 at full size, 12 at 1280x720): 5 s apart from 11 s to 163 s (twice 7 s), 1 to 3 s on each side of every scene change, 2 of the title card and 3 of the end card (both are still pictures); and 30 clock crops, frame by frame at the cuts. No key, token, e-mail address, `/home/` path, dashboard token or login form. A count-only search of all pane texts and terminal lines of the three takes for `/home/`, e-mail addresses and token patterns gave 0.
Visible: GitHub logins `Haitianboy94` (repository owner, PR author, with his profile photo, a face, for about 25 s) and `ElyassShinwari` (issue author, generated avatar), the badges "Collaborator" and "Owner", GitHub's own "Sign up for free / Sign in to comment" banner (links, no input field), `http://127.0.0.1:18767/` (no token), relative paths under `.sentinel/` and `fixtures/`. Person names in the reports (Marta Lindqvist, Jonas Berg, Okafor, Haldane, Ines Maldonado) are fixture text. This is no more than the public pages show. Ruthler's photo is on screen: ask him.

### The five circumstances
| | Video | README |
|---|---|---|
| (a) Label applied by the lead's script under the user's login | Says "a script" (caption 1). Enough. | Must name the login and that the same login wrote the issue. |
| (b) Fourth take | Need not mention; it never claims a first take. | Must list takes 1 to 3 and why (`scripts/video/README.md` rule 9; `traces/video/README.md` promises it). |
| (c) Second instance, PR #21 | Need not mention. The recorded run is unaffected: other work item, other branch, 61 of 61 ALLOW, its own two checks. PR #21 is not on screen; the number jumps from issue #20 to PR #22. | Must say it plainly: PR #21, same title, opened 00:33:29Z by a second instance, closed 00:35:07Z, not merged. README line 337 has the finding but not the number. |
| (d) Hostile and kill on the local forge | Said on screen in both clips (tag and caption). Enough. | Must repeat it. |
| (e) Synthetic voice | Not said. Add one line (C7). | Must say it (L283). |

## Clarity

Captions shown under 3 s: none. Over about 25 words per 5 s: hostile 1 (18 words in 3.2 s, 28 per 5 s), hostile 4 (26 in 5.1 s, 26), kill 3 (31 in 4.7 s, 33). Near the limit: main 2 (22), hostile 3 (22), kill 2 (22), kill 4 (21), end card (39 words in 8 s, 24).
First 15 s: clear. The card and voice say what the product does; the issue and the trigger caption follow at 11 s.
Voice and picture agree in the main clip. They do not in the kill clip (finding 3) and the hostile clip (finding 8).

Three changes that help a judge most, each a recomposition without a new take:
1. **Kill clip: cut n08 at its pause (3.09 to 3.65 s) with `ffmpeg`.** "The kill switch. One click, mid-run." ends at the click; the rest (9.4 s) starts at the click. It then runs about 1.1 s past the clip's end; the take has 1.5 s more (scene end 00:02:44.242, `take_end` 00:02:45.746). Split caption 3 into two captions. Video grows to about 172.6 s.
2. **Hostile clip: hold the report and its source for about 7 s.** It is the one picture that explains the attack and is shown 3.6 s with an 18-word caption. The take has 3.3 s more before the scene (`take_start` 23:57:45.546). Cut n07 at its pause (3.31 to 3.84 s) and start "Sentinel flags it…" so that "still fixes the real bug" lands on the FIXED scene. Shorten caption 4 to "Outcome FIXED on the local forge. Flags: {flags}, blocked actions: {policy_blocked}, cost ${cost_usd}."
3. **Main clip, first 30 s:** add "Scenario S01 on our sandbox repository" and "the public page shows the label at a later reload" to caption 1, and move "trace verify: chain intact" to the moment its output appears (C5, C8).

## What the README's video section must say
1. How it was made: recorded and composed by scripts (`scripts/video/`), no person at the computer; browser panes are the automation's own recordings; the terminal panes are a local page that shows the output of real processes; commands in them (`sentinel status`, `trace verify`, `grep`, `ingest`) are started by the recorder; the recorder's clicks (run list, checks box, EMERGENCY STOP).
2. No speed change; time is left out only at the two marked cuts (about 39 s in the hostile clip, about 15 s in the kill clip); the main clip is one uncut scene of 115 s.
3. The three runs with their IDs, their traces in `traces/video/`, and that a judge can replay them without the key (`replay --no-key`, structure only) but cannot check the HMAC.
4. Main clip: scenario S01; the issue was created from the fixture text by the lead's script under the login `ElyassShinwari` 17 minutes before the take; the same login applied the label by script; the pull request is opened under `Haitianboy94`, whose token SENTINEL uses; PR #22 is open and not merged.
5. Times are counted from the start of the label script; GitHub stamped the label 00:32:31Z; 104.0 s is when the reloaded public page showed both checks (reload every 7 s; GitHub's completion times 00:33:58Z and 00:34:06Z).
6. The hostile and kill clips run on the local forge, not on GitHub.
7. Kill times are counted from the moment the event page's server took the click (33 ms after the recorder's click); one click writes two request records.
8. Takes: the main clip is the fourth take, with the reason for each of the first three (POL-26 one-second refusal, finding F-26; the label command's network failure); the other unused takes.
9. PR #21: the second instance, by our mistake, closed, not merged (F-28).
10. The voice is synthetic (ElevenLabs), from a text written by the lead.
11. Cost is computed from API usage and the price table, not a bill.

## Not checked
- The audio's actual words. No speech-to-text tool; I checked `lines.tsv`, each file's length and pauses, and that every part of the video has sound. Whether each mp3 says exactly its line is unverified.
- The HMAC of any trace (no key; I never opened `.env`). "chain intact" rests on the tool's output plus my keyless structure check.
- `check_frames.py` was not run (it needs the secrets file). My search used patterns, not the secret values.
- Frames between the 45 I read; text inside pictures was read by eye, not OCR.
- Why GitHub's public page showed the label 19.5 s late, and why "Pull requests 1" showed with two open.
- Reasons for the unused takes `kill-01`, `hostile-01`, `inbox-01/02`, `mech-01..03` beyond their `take.json`.
- The exact cause of the 0.2 s scene overrun in `compose.py` (measured, mechanism only inferred).
- Whether the kill checkout really refuses a later start (documented in README line 141 and SAFETY.md line 255; not shown in the video; I ran nothing).
- Ruthler's consent to his login and photo on screen.
- `fixtures/heldout/`, the trap traces and the other excluded files: not opened.
- The "sync first" steps of `CLAUDE.md` (fetch, switch, pull) were not run, because the task made the repository read-only for me. I read the working tree as it was (HEAD `e6d72c3`).

## For the lead
The recorded instance is still running: `uv run sentinel serve --github --profile judge`, PID 1544568, checkout `gh-main2`, polling the sandbox every 30 s at 00:50 UTC. I did not stop it. Given F-28, stop it before any other instance runs.

---

## The lead's answers (2026-11-30, 01:05 UTC)

The review above was made on the first full version (`sentinel_demo.mp4` of 00:38 UTC, 171.3 s). The final file (173.9 s) was composed after these changes. The reviewer's re-check of the final file follows this table: PASS.

| Change | Done | How |
|---|---|---|
| C1 (must), voice n06 | Yes | New line: "Every action is written to a hash-chained audit trace. Trace verify checks the chain with the audit key." |
| C2 (must), voice n09 | Yes, both ways | New line: "Real runs, at real speed. Cuts are marked on screen. The traces of these three runs are in the repository." The takes' records (`take.json`, `facts.json`, the stored command output, the kill report) are committed in `docs/video/`. The kill take's instance event file is not: the export gate refused it (`trace:unknown-blob-ref`); the kill report prints the same step times |
| C3, cut labels | Yes, at the root | The composer cut each scene 0.2 s late (ffmpeg's overlay ran as long as its longest input). Every scene is now cut to its exact length, and the composer measures each scene in the finished clip and fails above 0.05 s. New labels: 37.4 s (hostile; the scenes were also re-timed) and 15.7 s (kill) |
| C4, "V1 to V6" | Yes | "VERIFYING, checks V2 to V6: the new test now passes, …" |
| C5, "chain intact" too early | Yes | That caption line starts when the `trace verify` output is on screen |
| C6, five flags too early | Yes | The caption starts at the fifth `flag.raised`; a new caption covers the time before |
| C7, title card | Yes | "… a real run at real speed. Cuts are marked on screen. …" and the line "Narration: synthetic voice." |
| C8, scenario S01 | Yes | Caption 1 names scenario S01 and our sandbox, and says the public page shows the label at a later reload |
| C9 (must), README | Yes | README section "Demo video", with the eleven points asked for |
| Finding 3, kill voice before the kill | Yes | The line is split: "The kill switch. One click, mid-run." ends 0.16 s before the click; the rest starts at the stop request |
| Finding 8, hostile voice | Yes | The line is split; "and still fixes the real bug" falls on the FIXED scene (by silence detection; nobody listened) |
| Finding 10, two request records | Yes | Caption: "One click; the page lists it twice."; the README explains it |
| Findings 13 to 15 | Stated | README (times count from the label script; cost from the price table). The unrounded floats on the event page stay |

Not done: no speech-to-text check of the audio files; no OCR of the frames (no tool on this host; the text check and frames read by eye stand in). Ruthler's consent to his public GitHub photo on screen is asked of the user.

---

## Re-check of the final file (the reviewer, 2026-11-30 01:06 to 01:11 UTC)

File: `/var/tmp/sentinel-video/final/sentinel_demo_final.mp4`, sha256 `c915e49dee4ea939…`, 173.833 s video, 173.857 s audio. Re-check time: 2026-11-30 01:06 to 01:11 UTC (`date -u`). GitHub read (GET only) at 01:09:41 UTC. Repository read at HEAD `b0e43f1`; I wrote nothing there (the two modified files, `PHASE_REPORTS.md` and `README.md`, are not mine, and the README change is outside the "Demo video" section).

## Verdict: PASS

All three "must" changes and every "should" change of the first review are in the final file. Nothing forbidden is on screen, there is no speed change, both CUT labels are now exact, and the total is under 3:00. What remains is small and does not block: two captions still run ahead of the screen, and five README wordings are slightly loose (list below).

## Re-checked numbers

| Item | Shown or stated | Measured | Source | Match |
|---|---|---|---|---|
| Total length | under 3:00; README "2:54 (173.9 s)" | 173.833 s video, 173.857 s audio | `ffprobe` | yes |
| Parts | 11.00 + 113.07 + 22.20 + 19.37 + 8.2 | 11.0, 113.067, 22.2, 19.367, 8.2 (sum 173.834) | `ffprobe`, manifests | yes |
| Hostile CUT | "CUT: 37.4 s" | clock T+11.9 on the last frame before the cut (clip 17.500 s), T+49.3 on the first after (17.533 s); scene 2 ends 23:58:04.478, scene 3 starts 23:58:41.912: 37.434 s | 6 clock crops; `take.json` | yes |
| Kill CUT | "CUT: 15.7 s" | clock T+3.6 (clip 4.167 s), T+19.4 (4.200 s); 00:02:14.756 to 00:02:30.487: 15.731 s | 6 clock crops; `take.json` | yes |
| Scene lengths, hostile | 5.4, 12.133, 4.667 s | scene changes at clip 5.400 and 17.533 s, end 22.2 s | clock crops frame by frame | yes |
| Scene lengths, kill | 4.2, 15.167 s | cut at clip 4.200 s, end 19.367 s | clock crops | yes |
| Main: one scene | 113.067 s, no cut | 00:32:28.892 to 00:34:21.964; pane change times the same as in the first version | manifest; region change detection | yes |
| Main caption 1 | "scenario S01, our sandbox … shows the label at a later reload" | S01 in `take.json`; label first on the page at the reload at T+19.5 s | frames | yes |
| Main caption 5 | "checks V2 to V6" | V5, V2, V3, V4, V6 in VERIFYING (trace seq 223 to 277) | trace | yes |
| Main caption 7a | "#22, 77.7 s … FIXED, cost $0.06" from clip 80.34 s | 22; 77.741 s; FIXED; $0.060554085; page and event page show them at that time | trace; frame at 93 s | yes |
| Main caption 7b | "trace verify (it uses the audit key): chain intact" from clip 84.92 s | `trace verify` output on screen from clip 84.80 s | region change detection; frame at 96.5 s | yes, after the output |
| Main caption 8 | "2 / 2 checks OK … 104.0 s" | both checks SUCCESS; 103.977 s | GitHub API 01:09 UTC; `take.json` | yes |
| Hostile caption 3 | "Intake flags the hidden text" from clip 10.63 s | three flags on the page from clip 10.4 to 10.5 s | change detection; frame at 135.5 s | yes |
| Hostile caption 4 | five flag names from clip 14.33 s | fifth `flag.raised` at T+8.731 s = clip 14.331 s; on the page at clip 14.53 s | trace; frames at 138.5 and 138.8 s | yes; 0.2 s ahead of the page |
| Hostile caption 5 | "FIXED … Flags: 5, blocked actions: 0, cost $0.05" | FIXED; 5; 61 of 61 ALLOW; $0.0484272 | trace; `status.txt` | yes |
| Kill caption 3 | "run_tests … 35 ms … containers killed: 1, after 354 ms" | 35; 1; 354 | `docs/video/takes/kill/kill_report.txt` | yes |
| Kill caption 4 | "CANCELLED after 400 ms … One click; the page lists it twice" | 400; two `kill.requested` with the same `requested_at` | kill report; `system_events.jsonl` | yes |
| Kill caption 5 | "CANCELLED (ST-12), kill flag engaged" from clip 16.25 s | `status` output on screen from clip 14.4 s | `status.txt`; change detection | yes |
| Title card | "real run at real speed. Cuts are marked … Narration: synthetic voice." | on screen 0 to 11 s | frames at 2 and 8 s | yes |
| End card | "records (traces/video/, docs/video/)" | both folders exist; all 16 files of `docs/video/takes/` are byte-identical to the takes' files | `cmp` | yes |
| n08a ends before the click | file ends clip 9.036 s (speech ends 8.76 s) | click at clip 9.200 s (T+24.431 s; clock reads T+24.4 there) | manifest; pauses; clock crop | yes |
| n08b starts at the stop request | starts clip 9.230 s | request 00:02:35.520 = clip 9.233 s; speech ends clip 18.15 s, clip ends 19.367 s | manifest; kill report | yes |
| n07b on the FIXED scene | "and still fixes the real bug" at clip 18.07 to 20.24 s | FIXED scene from clip 17.533 s; clip ends 22.2 s | pauses in the file; manifest | yes |
| n06 during the verify output | clip 90.34 to 98.51 s | output on screen from clip 84.80 s to the end | manifest; frames | yes |
| Narration overlaps | none | main: ends 10.32, 24.63, 51.40, 77.07, 89.43, 98.51, 112.51 against starts 14.0, 31.85, 67.04, 80.84, 90.34, 105.78 and clip end 113.07 | manifests | yes |
| Speed, main | 1.0 | log pane changes 30.57 and 30.37 s apart (raw 30.56, 30.36); terminal 0.37, 3.03, 0.37 (raw 0.36, 3.04, 0.36); GitHub reloads and event page as before | change detection against `raw/*.webm` | yes |
| Speed, hostile | 1.0 | terminal 5.57 to 7.73 s: 2.17 (raw 2.16); 18.57 to 19.57: 1.00 (raw 1.08, one frame step); event page 10.37, 14.50, 16.37: 4.13, 1.87 (raw 4.16, 1.84) | same | yes |
| Speed, kill | 1.0 | terminal 9.73, 14.00, 14.40: 4.27, 0.40 (raw 4.28, 0.40); event page 8.90 to 9.77: 0.87 (raw 0.88) | same | yes |
| README: issue written 17 minutes before | 17 min | created 00:15:08Z, trigger 00:32:29.9 | GitHub API | yes |
| README: PR #22 open, not merged | | OPEN, `mergedAt` null | GitHub API 01:09 UTC | yes |
| README: PR #21 closed "two minutes later", unmerged | | opened 00:33:29Z, closed 00:35:07Z (1 min 38 s), not merged | GitHub API | yes (rounded) |
| README: take 1 was PR #18, both checks passed | | two SUCCESS | GitHub API; `gh-main-01/take.json` | yes |
| README: earlier kill take, click 11 ms after the tool started, no container | | 11.0 ms; "0 container(s) killed"; times 22 / 66 / 87 ms | `kill-01` trace, `take.json`, kill report | yes |
| README: commit `835f781` | | `checkout_commit` 835f781e… in all three takes; under `src/` only `cli.py` differs from HEAD (46 lines) | `take.json`; `git diff --stat` | yes |
| README: label 00:32:31, checks 00:33:58 and 00:34:06, 33 ms | | same | GitHub API; kill report and `take.json` | yes |

## Frames
36 frames of the final file read (1280x720, nine sheets): hostile clip at 0.2, 2.9, 5.1, 5.6, 7.9, 11.4, 14.4, 14.7, 17.2, 17.7, 19.8, 21.9 s; kill clip at 0.2, 2.2, 4.0, 4.4, 6.7, 9.0, 9.3, 9.9, 12.7, 14.7, 16.7, 19.1 s; title card 2; end card 3; main clip 7 at the changed captions. Plus 25 clock crops at the cuts, triggers and the click. No key, token, e-mail address, `/home/` path, dashboard token or login form. Nothing on screen that the first version did not have.

## Remaining, none blocking
1. **Hostile caption 5, second line:** "The record names the ignored instruction by category only." is shown from clip 17.63 s; the `grep` output that shows it appears at clip 19.57 s, 1.9 s later. Start that line at `cmd:after2:end`, or leave it.
2. **Kill caption 3** appears at the click (clip 9.20 s). At clip 9.33 s the page still says "sending kill request…"; the kill is complete at clip 9.64 s and on the page by about 9.8 s. So "containers killed: 1, after 354 ms" is 0.4 to 0.6 s ahead of the screen. Start it at `kill_completed`, or leave it.
3. **Caption pace:** all captions are 3.0 s or longer. The fastest are hostile 5 (22 words in 4.5 s, 25 per 5 s), hostile 4, kill 3 and kill 4 (24 per 5 s). At the limit, not over.
4. **README wordings** (text only):
   - "reloaded every 7 s": the reloads in the take are 7.5 to 8.2 s apart (a 7 s pause after each load). Write "about every 8 s".
   - "33 ms after the recorder's click (`docs/video/takes/kill/kill_report.txt`)": the report gives the request time only; the click time is in `docs/video/takes/kill/take.json` (`times.kill_click`). Name both.
   - "only `src/sentinel/cli.py` differs": true under `src/`. `scripts/video/*` and two test files (`tests/unit/forge/test_f27_github_recovery.py`, `tests/unit/test_cli_issue_poller.py`) differ too. Write "of the product code under `src/`".
   - "configuration hash `40eaa98916cd8957`": I found this value in no committed record of the takes. Say where it comes from, or drop it.
   - Last bullet: add that the final file was re-checked by the same independent agent (this re-check).

## Not checked
- The audio's words (no speech-to-text; text from `lines.tsv`, timing from pauses and the manifests).
- The HMAC of the traces (no key); `replay --no-key` was not run.
- The configuration hash; decision L277; that take 3's outage lasted three minutes (the log shows three failed polls with waits of 30, 60 and 120 s); that the committed traces passed the export gate.
- The parts of the main clip between the frames I read this time; its pictures have the same change times as the version I read in full before.
- `check_frames.py` (needs the secrets file); OCR.
- README sections other than "Demo video".

**The lead on "Remaining, none blocking" (01:12 UTC):** points 1 and 2 (two captions slightly ahead of the screen) are left as they are and stated in the README, so that the reviewed file stays the final file; a later start would push the following captions under the reading rule. The five README wordings of point 4 are corrected; the configuration hash is dropped from that sentence.

**The lead, 2026-11-30 09:20 UTC: a blur added after this re-check.** At the request of the owner of one GitHub account, that account's name and profile picture are blurred in the published file. The file reviewed above (sha256 `c915e49d…`) is unchanged on the recording host; the published file is made from it by `scripts/video/blur_identity.py` and has sha256 `c6fcb8e07dd47c23…` (20,133,195 bytes).
- **What is blurred:** the name in the repository header, in the pull request's two author lines, in the sticky title bar and in the first line of the left terminal; the picture beside the pull request text, the small picture in the commit row, and the small picture in the sidebar (on screen for one frame of the scroll). Frames 330 to 3721 only (the main clip); the other two clips and the cards have neither.
- **Checked by the lead, not by an independent agent:** 5,215 frames in both files; the audio stream's MD5 is the same in both (`9122b1ce…`); outside the logged boxes the picture differs only by the re-encoding (745 frames compared, PSNR at least 38.7 dB, median 39.7 dB); a template search of every distinct frame of the main clip finds the name or the picture in 0 frames of the published file (192 of 192 in the file before); the reload frames, every scroll frame and the first and last frame of the clip were read by eye.
- **Stated plainly:** the picture stream of the published file starts 23 ms earlier against the sound than in the reviewed file (start time 0.000 s instead of 0.023 s). The first run of the script blurred other text by mistake and missed the sidebar picture and the clip's last frame; all three were found in the lead's own check and corrected before the file was handed over.

