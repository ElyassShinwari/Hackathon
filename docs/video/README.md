# Records of the takes shown in the demo video

For each of the three takes the video shows: `take.json` (the recorder's wall-clock times: trigger, state changes, pull request, check result), `facts.json` (the values the captions are filled from, each with its source), and the stored output of `sentinel status`, `sentinel trace verify` and `sentinel trace stats` for the run. The kill take also has its kill report.

| Folder | Clip | Run | Trace |
|---|---|---|---|
| `takes/main_github/` | Main clip (GitHub mode) | `01M8MXX30XFFFKM5D0HGJH74CN` | `traces/video/01M8MXX30XFFFKM5D0HGJH74CN.jsonl` |
| `takes/hostile/` | Hostile report (local forge) | `01M8MVWTJX48062Y1AX8M48E5D` | `traces/video/01M8MVWTJX48062Y1AX8M48E5D.jsonl` |
| `takes/kill/` | Kill switch (local forge) | `01M8MW4R6CBZ0A5BS24NTCBJDA` | `traces/video/01M8MW4R6CBZ0A5BS24NTCBJDA.jsonl` |

Not here: the raw pane recordings (large files) and the kill take's instance event file. The export gate refused that file (rule `trace:unknown-blob-ref`), so it is not published; the kill report in `takes/kill/` prints the same step times.

The paths in these files point into the recording folders on the recording host (`/var/tmp/sentinel-video/`). How the video is made: `scripts/video/README.md`.
