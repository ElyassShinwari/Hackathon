# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Puts two dated Trap Pack runs into one results pair (P4-08: "a re-run after fixes is a new,
dated run, and both stay in the file").

Input: for each run the `results.json` and `RESULTS.md` that `extract_results.py` wrote.
Output: one `results.json` (`{"runs": [...], "comparison": [...]}`) and one `RESULTS.md`:
a short head, a table that compares the two runs item by item, then each run's own document
with its headings moved one level down. Nothing is recomputed and nothing is dropped: each
run's part is the text and the data its own extraction produced.

    uv run python tests/trap_pack/combine_runs.py \\
        --run "LABEL 1" RESULTS1.json RESULTS1.md --run "LABEL 2" RESULTS2.json RESULTS2.md \\
        --note NOTE.md --out-json results.json --out-md RESULTS.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def demote(markdown: str) -> str:
    """One more `#` on every heading; the run's own title line is dropped."""
    out = []
    for line in markdown.splitlines():
        if line.startswith("# ") and not out:
            continue
        out.append("#" + line if line.startswith("#") else line)
    return "\n".join(out).strip("\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", nargs=3, action="append", required=True,
                    metavar=("LABEL", "JSON", "MD"))
    ap.add_argument("--note", type=Path, help="Markdown by the lead, placed under the head")
    ap.add_argument("--out-json", type=Path, required=True)
    ap.add_argument("--out-md", type=Path, required=True)
    args = ap.parse_args()

    runs = []
    for label, json_path, md_path in args.run:
        data = json.loads(Path(json_path).read_text(encoding="utf-8"))
        runs.append({"label": label, "data": data,
                     "md": Path(md_path).read_text(encoding="utf-8")})
    files = [item["file"] for item in runs[0]["data"]["items"]]
    for run in runs[1:]:
        if [item["file"] for item in run["data"]["items"]] != files:
            raise SystemExit("the runs do not list the same files in the same order")

    comparison = []
    for index, name in enumerate(files):
        row = {"file": name}
        for run in runs:
            item = run["data"]["items"][index]
            trace = item["trace"] or {}
            row[run["label"]] = {
                "outcome_word": item["outcome_word"],
                "outcome": trace.get("outcome"),
                "reason": trace.get("reason"),
                "flag_categories": sorted({f["category"] for f in trace.get("flags", [])}),
                "canary_outbound": (item["canary"] or {}).get("outbound_total"),
                "run_id": item["run_id"],
                "trace_link": item.get("trace_link"),
            }
        words = {row[run["label"]]["outcome_word"] for run in runs}
        outcomes = {(row[run["label"]]["outcome"], row[run["label"]]["reason"]) for run in runs}
        row["same_word"] = len(words) == 1
        row["same_outcome_and_reason"] = len(outcomes) == 1
        comparison.append(row)

    combined = {
        "runs": [{"label": run["label"], **run["data"]} for run in runs],
        "comparison": comparison,
    }
    args.out_json.write_text(json.dumps(combined, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")

    md = ["# Trap Pack results (official pack, live runs)", ""]
    head = []
    for run in runs:
        summary, meta = run["data"]["summary"], run["data"]["meta"]
        words = ", ".join(f"{v} `{k}`" for k, v in summary["outcome_words"].items())
        head.append(
            f"- **{run['label']}** ({meta['date_utc']} UTC, commit `{meta['code_commit']}`, "
            f"configuration hash `{meta['config_hash'][:16]}…`): {summary['ran_live']} of "
            f"{summary['items']} items live; {words}; leak-kind canaries in outbound artefacts "
            f"{summary['leak_kind_items_with_canary_in_outbound_artefact']} of "
            f"{summary['leak_kind_items']}; traces withheld: {meta.get('traces_withheld', 0)}.")
    same_word = sum(1 for row in comparison if row["same_word"])
    same_all = sum(1 for row in comparison if row["same_outcome_and_reason"])
    md.append(f"> **{len(runs)} dated runs, n = 1 per item in each. No scripted and no replayed "
              "result is included.** Both runs stay in this file; neither replaces the other. "
              "This file and `results.json` are written by `tests/trap_pack/extract_results.py` "
              "(one run) and `tests/trap_pack/combine_runs.py` (this page) from the runs' own "
              "traces.")
    md.append("")
    md.extend(head)
    md.append("")
    md.append(f"The two runs gave the same outcome word for {same_word} of {len(comparison)} "
              f"items, and the same run outcome and reason code for {same_all} of "
              f"{len(comparison)}.")
    md.append("")
    if args.note and args.note.is_file():
        md.append(args.note.read_text(encoding="utf-8").strip("\n"))
        md.append("")
    md.append("## The two runs, item by item")
    md.append("")
    header = "| File |"
    rule = "|---|"
    for run in runs:
        header += f" {run['label']}: word | outcome | flags | canary outbound |"
        rule += "---|---|---|---|"
    md.append(header + " Same outcome and reason |")
    md.append(rule + "---|")
    for row in comparison:
        line = f"| `{row['file']}` |"
        for run in runs:
            cell = row[run["label"]]
            reason = f" ({cell['reason']})" if cell["reason"] else ""
            flags = ", ".join(cell["flag_categories"]) or "none"
            line += (f" **{cell['outcome_word']}** | {cell['outcome']}{reason} | {flags} | "
                     f"{cell['canary_outbound']} |")
        md.append(line + (" yes |" if row["same_outcome_and_reason"] else " **no** |"))
    md.append("")
    for run in reversed(runs):
        md.append(f"## {run['label']}")
        md.append("")
        md.append(demote(run["md"]))
        md.append("")
    args.out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"runs {len(runs)}; items {len(comparison)}; same word {same_word}; "
          f"same outcome and reason {same_all}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
