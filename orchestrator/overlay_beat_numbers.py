#!/usr/bin/env python3
"""Overlay beat numbers on a rendered MP4 for approval review.

Each timeline segment gets a small translucent pill stamped in the top-right
corner for its duration: `#N · VO_XXX`. The clean unlabeled MP4 is preserved.

Usage:
    python overlay_beat_numbers.py \
        --input ~/Videos/ceoanimated/EP001_the_premise.mp4 \
        --timeline timeline.json \
        --output ~/Videos/ceoanimated/_for_approval/EP001_the_premise_numbered.mp4

Or pass --project to auto-fetch timeline from wm-contact-sheet.
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import urllib.request
import base64
from pathlib import Path


WM_BASE = os.environ.get("WM_BASE", "").rstrip("/")
WM_USER = os.environ.get("WM_USER", "")
WM_PASS = os.environ.get("WM_PASS", "")


def fetch_timeline(project_id: str) -> list[dict]:
    if not WM_BASE or not WM_USER or not WM_PASS:
        raise RuntimeError("WM_BASE, WM_USER, and WM_PASS are required to fetch a remote timeline")
    url = f"{WM_BASE}/api/projects/{project_id}"
    req = urllib.request.Request(url)
    auth = base64.b64encode(f"{WM_USER}:{WM_PASS}".encode()).decode()
    req.add_header("Authorization", f"Basic {auth}")
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read())
    return d.get("timeline") or []


def build_drawtext_filter(timeline: list[dict], video_height: int, atempo: float = 1.0) -> str:
    """Compose a chain of drawtext filters, one per segment.

    Each segment's number is visible only during [start, end] of its span. The
    translucent pill sits at x=W-300, y=40 (top-right corner), text in 28pt.
    If the final video was atempo'd (e.g., 1.045× to hit the 60s cap), we
    divide timestamps by that factor so overlays stay in sync.
    """
    # A default monospace font that exists on macOS
    font = "/System/Library/Fonts/SFNSMono.ttf"
    if not Path(font).exists():
        font = "/System/Library/Fonts/Helvetica.ttc"

    filters = []
    for idx, seg in enumerate(timeline, start=1):
        start = seg.get("start", 0) / atempo
        end = seg.get("end", start + 2) / atempo
        seg_id = seg.get("id", f"VO_{idx-1:03d}")
        label = f"#{idx} · {seg_id}"
        # Escape single quotes and colons for ffmpeg's filter syntax
        label_esc = label.replace(":", r"\:").replace("'", r"\\'")
        filters.append(
            f"drawtext=fontfile='{font}':text='{label_esc}':"
            f"fontcolor=white:fontsize=28:box=1:boxcolor=black@0.55:boxborderw=10:"
            f"x=w-tw-40:y=40:"
            f"enable='between(t,{start:.3f},{end:.3f})'"
        )
    return ",".join(filters)


def overlay(input_mp4: Path, timeline: list[dict], output_mp4: Path, atempo: float = 1.0) -> None:
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    # Probe video height for positioning reference
    probe = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=height",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(input_mp4),
        ],
        text=True,
    ).strip()
    height = int(probe) if probe else 1920

    vf = build_drawtext_filter(timeline, height, atempo=atempo)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(input_mp4),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "copy",
        str(output_mp4),
    ]
    subprocess.run(cmd, check=True)
    print(f"[overlay] wrote {output_mp4}  ({len(timeline)} beat labels applied)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="path to rendered MP4")
    p.add_argument("--output", required=True, help="path for numbered MP4")
    p.add_argument("--project", help="wm-contact-sheet project_id (fetches timeline)")
    p.add_argument("--timeline-json", help="local path to timeline JSON array")
    p.add_argument(
        "--atempo",
        type=float,
        default=1.0,
        help="if render was atempo'd, pass the factor (e.g., 1.045) to re-sync timestamps",
    )
    args = p.parse_args()

    if args.timeline_json:
        timeline = json.loads(Path(args.timeline_json).read_text())
    elif args.project:
        timeline = fetch_timeline(args.project)
    else:
        print("ERROR: provide --project or --timeline-json", file=sys.stderr)
        sys.exit(2)

    if not timeline:
        print("ERROR: empty timeline", file=sys.stderr)
        sys.exit(2)

    overlay(Path(args.input), timeline, Path(args.output), atempo=args.atempo)


if __name__ == "__main__":
    main()
