#!/usr/bin/env python3
"""Final render wrapper for series-video-producer shorts.

Responsibilities beyond plain render_from_supabase.py:
  1. Resolve the project's Seedance VO_000 intro clip (if is_video=true) and
     concatenate it at the front of the rendered timeline via ffmpeg concat
     demuxer — the upstream renderer doesn't handle in-timeline video yet.
  2. Pass the Finance Bro pinned subtitle defaults (Shorts Framework § 10)
     unless overridden by --subtitles.
  3. Enforce the 60s short cap — warn if the final file is over; never auto-
     atempo behind the user's back.

Usage:
    python render.py --project <id> [--end-seg VO_016] \
                     [--intro-clip /path/to/intro.mp4] \
                     [--out /path/to/output.mp4]

The upstream renderer lives at:
    ~/.openclaw/video-pipeline/scripts/render_from_supabase.py
"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

UPSTREAM = Path.home() / ".openclaw/video-pipeline/scripts/render_from_supabase.py"

# Finance Bro pinned defaults — Shorts Framework § 10.
DEFAULT_SUBTITLES = {
    "enabled": True,
    "fontSizeRatio": 0.033,
    "vAlign": "bottom",
    "hAlign": "center",
    "showBackground": False,
    "singleLine": False,
    "color": "#ffffff",
    "bold": True,
    "disabledIds": ["VO_000"],
}


def _ffprobe_duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path),
    ], text=True).strip()
    return float(out) if out else 0.0


def _run_upstream(project_id: str, end_seg: str, subtitles: dict) -> Path:
    cmd = [
        "python3", str(UPSTREAM),
        "--project", project_id,
        "--end-seg", end_seg,
        "--subtitles", json.dumps(subtitles),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"render_from_supabase exited {result.returncode}")
    # Last stdout line is the mp4 path (contract of render_from_supabase.py).
    last = [ln for ln in result.stdout.strip().splitlines() if ln.strip()][-1]
    p = Path(last)
    if not p.exists():
        raise RuntimeError(f"renderer printed path but file missing: {p}")
    return p


def _concat(intro: Path, body: Path, out: Path) -> None:
    """ffmpeg concat demuxer. Requires matching streams; we re-encode to
    a canonical profile to guarantee alignment."""
    with tempfile.TemporaryDirectory() as td:
        tmp_intro = Path(td) / "intro.mp4"
        tmp_body = Path(td) / "body.mp4"
        # Re-encode both to a common profile so concat works cleanly.
        profile = [
            "-c:v", "libx264", "-preset", "medium", "-crf", "19",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-vf", "scale=1080:1920:flags=lanczos,setsar=1",
        ]
        for src, dst in [(intro, tmp_intro), (body, tmp_body)]:
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
            # Add silent audio to intro if missing — concat needs matching streams.
            if src == intro:
                probe = subprocess.run(
                    ["ffprobe", "-v", "error", "-select_streams", "a",
                     "-show_entries", "stream=codec_type",
                     "-of", "default=noprint_wrappers=1:nokey=1", str(src)],
                    capture_output=True, text=True,
                )
                if "audio" not in probe.stdout:
                    cmd = [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(src),
                        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                        "-shortest",
                    ]
            cmd.extend(profile + [str(dst)])
            subprocess.run(cmd, check=True)
        list_file = Path(td) / "concat.txt"
        list_file.write_text(f"file '{tmp_intro}'\nfile '{tmp_body}'\n")
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy", str(out),
        ], check=True)


def _find_intro_clip(project_id: str) -> str | None:
    """Check timeline for VO_000 with is_video=true; return its frame_url."""
    bundle = api.bundle(project_id)
    tl = bundle.get("timeline") or []
    for seg in tl:
        if seg.get("id") == "VO_000" and seg.get("is_video"):
            return seg.get("frame_url")
    return None


def _download_clip(url: str) -> Path:
    import urllib.request
    td = Path(tempfile.mkdtemp(prefix="intro_"))
    dst = td / "intro.mp4"
    with urllib.request.urlopen(url, timeout=60) as r:
        dst.write_bytes(r.read())
    return dst


def run(project_id: str, end_seg: str, intro_clip: Path | None,
        out_path: Path | None, subtitles: dict | None) -> Path:
    sub = dict(DEFAULT_SUBTITLES)
    if subtitles:
        sub.update(subtitles)

    print(f"[render] upstream render: {project_id} end={end_seg}", flush=True)
    body_mp4 = _run_upstream(project_id, end_seg, sub)
    body_dur = _ffprobe_duration(body_mp4)
    print(f"[render] body: {body_mp4.name} · {body_dur:.2f}s", flush=True)

    # Resolve intro
    resolved_intro: Path | None = intro_clip
    if not resolved_intro:
        url = _find_intro_clip(project_id)
        if url:
            print(f"[render] fetching VO_000 Seedance intro: {url}", flush=True)
            resolved_intro = _download_clip(url)

    if out_path is None:
        out_path = body_mp4.with_name(body_mp4.stem + "_final.mp4")

    if resolved_intro:
        intro_dur = _ffprobe_duration(resolved_intro)
        print(f"[render] concat intro {intro_dur:.2f}s + body {body_dur:.2f}s "
              f"= {intro_dur + body_dur:.2f}s → {out_path}", flush=True)
        _concat(resolved_intro, body_mp4, out_path)
    else:
        print(f"[render] no intro clip → copying body to {out_path}", flush=True)
        subprocess.run(["cp", str(body_mp4), str(out_path)], check=True)

    final_dur = _ffprobe_duration(out_path)
    if final_dur > 60.0:
        print(f"[render] WARNING: final duration {final_dur:.2f}s exceeds 60s "
              "Shorts cap. Trim narration or tighten pacing; do NOT silently "
              "atempo.", file=sys.stderr)
    else:
        print(f"[render] final {final_dur:.2f}s — under 60s cap ✓", flush=True)
    return out_path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--end-seg", default="VO_016")
    p.add_argument("--intro-clip", default=None)
    p.add_argument("--out", default=None)
    p.add_argument("--subtitles", default=None,
                   help="JSON string overriding pinned defaults")
    args = p.parse_args()
    sub = json.loads(args.subtitles) if args.subtitles else None
    out = run(args.project, args.end_seg,
              Path(args.intro_clip) if args.intro_clip else None,
              Path(args.out) if args.out else None,
              sub)
    print(out)


if __name__ == "__main__":
    main()
