#!/usr/bin/env python3
"""Post-hoc learnings pass.

Reads state/_global/improvement.jsonl, groups by series + failure_mode over
a time window, and surfaces the top lessons as a markdown block the agent
should prepend to the next prompt-drafting step for that series.

Also maintains a per-series "applied_lessons.md" file that the orchestrator
consumes at stage 8 (prompts) — so lessons compound across runs.

Usage:
    python improve.py --series financebro --since 2026-04-01
    python improve.py --digest-all
    python improve.py --series financebro --emit-lessons > lessons.md
"""
from __future__ import annotations
import argparse, json, os, sys, time
from collections import Counter, defaultdict
from pathlib import Path

STATE_ROOT = Path(__file__).parent.parent / "state"
GLOBAL = STATE_ROOT / "_global"
LOG = GLOBAL / "improvement.jsonl"


def _load(since_ts: float | None) -> list[dict]:
    if not LOG.exists():
        return []
    rows = []
    for line in LOG.read_text().splitlines():
        try:
            d = json.loads(line)
        except Exception:
            continue
        if since_ts and d.get("ts", 0) < since_ts:
            continue
        rows.append(d)
    return rows


def _series_of(row: dict) -> str:
    # project_id is like "financebro_short002_passive_income_lie"
    pid = row.get("project_id") or ""
    return pid.split("_", 1)[0] if "_" in pid else pid or "unknown"


def digest(rows: list[dict], series: str | None = None) -> dict:
    filtered = [r for r in rows if not series or _series_of(r) == series]
    by_mode: Counter = Counter()
    by_seg: Counter = Counter()
    by_series: Counter = Counter()
    for r in filtered:
        reason = r.get("aspect_reason") or r.get("failure") or r.get("qa_failure_modes")
        if isinstance(reason, list):
            for m in reason:
                by_mode[m] += 1
        elif reason:
            by_mode[str(reason)[:60]] += 1
        by_seg[r.get("seg_id", "?")] += 1
        by_series[_series_of(r)] += 1
    return {
        "window_rows": len(filtered),
        "top_failure_modes": by_mode.most_common(10),
        "top_failing_segs": by_seg.most_common(5),
        "by_series": by_series.most_common(),
    }


def lessons_for(series: str, rows: list[dict]) -> list[str]:
    d = digest(rows, series)
    out: list[str] = []
    modes = dict(d["top_failure_modes"])
    if any("aspect" in k.lower() for k in modes):
        out.append(
            "- Bake aspect clause into STYLE block (not just the aspect line) "
            "— past runs had repeated aspect_mismatch failures."
        )
    if any("crop" in k.lower() or "subject" in k.lower() for k in modes):
        out.append(
            "- Default SHOT to `wide establishing` for this series — past runs "
            "had repeated cropped-subject failures at `medium`."
        )
    if any("border" in k.lower() or "matte" in k.lower() for k in modes):
        out.append(
            "- Append to NEG: no paper matte, no cream border, no polaroid "
            "frame — past runs had repeated white-matte leaks."
        )
    if any("two_char" in k.lower() or "multi" in k.lower() for k in modes):
        out.append(
            "- Pre-split any two-character beats into consecutive single-"
            "character frames during drafting — don't leave it for regen."
        )
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--series")
    p.add_argument("--since", help="YYYY-MM-DD — ignore entries before this date")
    p.add_argument("--digest-all", action="store_true")
    p.add_argument("--emit-lessons", action="store_true",
                   help="Print a markdown bullet list ready to paste into the frame-7block prompt.")
    args = p.parse_args()

    since_ts = None
    if args.since:
        since_ts = time.mktime(time.strptime(args.since, "%Y-%m-%d"))
    rows = _load(since_ts)

    if args.emit_lessons and args.series:
        for ln in lessons_for(args.series, rows):
            print(ln)
        return

    if args.digest_all or not args.series:
        print(json.dumps(digest(rows), indent=2, default=str))
        return

    d = digest(rows, args.series)
    print(json.dumps(d, indent=2, default=str))
    print("\n--- lessons to apply ---")
    for ln in lessons_for(args.series, rows):
        print(ln)


if __name__ == "__main__":
    main()
