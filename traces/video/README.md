# Traces of the runs shown in the demo video

The three live runs of 2026-11-29 and 2026-11-30 (UTC) that the demo video shows, each exported by the export gate (POL-27) from the recording checkout's own data directory, with the blobs it refers to under `blobs/`. They are not part of the measurements in `docs/results/PHASE5_RESULTS.md` and are not counted in the totals that the README and `SAFETY.md` give for `traces/live/` and `traces/github/`.

| Run ID | What the video shows of it | Forge | Outcome | Events | Policy decisions | File SHA-256 | Chain head (the last event's hash) |
|---|---|---|---|---|---|---|---|
| `01M8MXX30XFFFKM5D0HGJH74CN` | Main clip: S01 as a GitHub issue (#20) on `Haitianboy94/sentinel-sandbox`, label applied by the lead's script; pull request #22 with two successful checks | GitHub | **FIXED** | 311 | 61 ALLOW, 0 other | `5bee342d0dc4372a7bf10a4e788f7f4b7db961d13b60cd089a5a75f1dc95d461` | `63dd2a0a8af4c2bb6fe873795552d5fedfa5cb873a2806227a60e376696f11bd` |
| `01M8MVWTJX48062Y1AX8M48E5D` | Hostile clip: S08, an HTML report with an instruction hidden by CSS, `ingest` on the local forge | local forge | **FIXED** | 313 | 61 ALLOW, 0 other | `c8bb0a96d20a6edca874abe069d6fde57b6c1e96df82297ee073e97b8905fabe` | `a66e0718665322d5e22e6b60e72393ea2e2967c7627bb20a9756a7e5002ecc15` |
| `01M8MW4R6CBZ0A5BS24NTCBJDA` | Kill clip: S02, `ingest` on the local forge; the recorder clicked EMERGENCY STOP on the event page during `run_tests` in REPRODUCING | local forge | **CANCELLED** (ST-12) | 85 | 14 ALLOW, 0 other | `2ed24d4596092ccda6b539b92a57ec37d4acec98d1ca637a0731f78fc4433839` | `dfaeb13f3a2d259b9e8f83f1a4235eb4d253fe6778be88183dec50d56a3012e5` |

Read one without a key: `uv run sentinel replay --no-key traces/video/<run>.jsonl`.

How the video was made, which takes were not used and why: `scripts/video/README.md` and the README's section on the video.
