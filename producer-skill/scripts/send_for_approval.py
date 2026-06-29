#!/usr/bin/env python3
"""Send a video to Telegram with Approve / Deny inline buttons for human QA.

The numbered MP4 (produced by overlay_beat_numbers.py) is sent to the RENDER
Telegram chat with two callback_data buttons:
    approve:<project_id>   → approval-service flips state to approved
    deny:<project_id>      → approval-service flips state to denied

Writes ~/.openclaw/approvals/<project_id>.json with the initial pending state
+ telegram_message_id (so the service can later editMessageReplyMarkup to
replace the buttons with a static "✅ approved" / "❌ denied" chip).

Usage:
    python send_for_approval.py \
        --project ceoanimated_short001_ballot_pen \
        --video /tmp/test_numbered.mp4 \
        --caption "CEOANIMATED SHORT001 Upstairs (awaiting approval)"
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


ENV_FILE = Path.home() / ".openclaw" / ".env"
APPROVALS_DIR = Path.home() / ".openclaw" / "approvals"


def load_env() -> dict[str, str]:
    env = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if "=" not in line or line.startswith("#"):
                continue
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    return env


def probe_video(path: Path) -> tuple[int, int, int]:
    """Return (width, height, duration_seconds_rounded)."""
    dim = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "csv=p=0", str(path),
        ],
        text=True,
    ).strip()
    w, h = (int(x) for x in dim.split(","))
    dur = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0", str(path),
        ],
        text=True,
    ).strip()
    return w, h, int(float(dur) + 0.5)


def send(project: str, video: Path, caption: str, allow_unqualified: bool = False) -> dict:
    """Send video to Telegram with Approve / Deny buttons.

    (The Codex chokepoint that gated this on `qa_passed_codex` was reverted
    2026-04-25 22:00 — Codex weekly token burn was unsustainable. The
    `allow_unqualified` parameter is kept for backwards compatibility but
    has no effect; sendVideo always fires.)
    """
    state_path = APPROVALS_DIR / f"{project}.json"

    env = load_env()
    token = env.get("RENDER_TELEGRAM_BOT_TOKEN") or os.environ.get("RENDER_TELEGRAM_BOT_TOKEN")
    chat = env.get("RENDER_TELEGRAM_CHAT_ID") or os.environ.get("RENDER_TELEGRAM_CHAT_ID")
    if not token or not chat:
        raise RuntimeError("RENDER_TELEGRAM_BOT_TOKEN / RENDER_TELEGRAM_CHAT_ID missing from .env")

    w, h, dur = probe_video(video)

    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Approve", "callback_data": f"approve:{project}"},
                {"text": "❌ Deny", "callback_data": f"deny:{project}"},
            ]
        ]
    }

    # Use curl for multipart upload (large video). reply_markup is JSON-encoded form field.
    cmd = [
        "curl", "-sS",
        "-X", "POST",
        f"https://api.telegram.org/bot{token}/sendVideo",
        "-F", f"chat_id={chat}",
        "-F", f"video=@{video}",
        "-F", f"caption={caption}",
        "-F", f"width={w}",
        "-F", f"height={h}",
        "-F", f"duration={dur}",
        "-F", "supports_streaming=true",
        "-F", f"reply_markup={json.dumps(keyboard)}",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"curl failed: {result.stderr}")
    resp = json.loads(result.stdout)
    if not resp.get("ok"):
        raise RuntimeError(f"Telegram rejected sendVideo: {resp}")

    msg = resp["result"]
    tg_msg_id = msg["message_id"]
    tg_chat_id = msg["chat"]["id"]

    # Write approval state — preserve qa_codex_at + qa_codex_summary if the
    # gate already populated them (the chokepoint gated us based on
    # qa_passed_codex; do not erase that history). Status moves to 'pending'
    # once the approval bubble is live (waiting for the reviewer's button press).
    APPROVALS_DIR.mkdir(parents=True, exist_ok=True)
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text())
        except Exception:
            state = {}
    state.update({
        "project_id": project,
        "status": "pending",
        "sent_at": int(time.time()),
        "numbered_mp4": str(video),
        "telegram_chat_id": tg_chat_id,
        "telegram_message_id": tg_msg_id,
        "video_dims": f"{w}x{h}",
        "video_duration_s": dur,
        "caption": caption,
    })
    state_path.write_text(json.dumps(state, indent=2))
    return state


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--video", required=True)
    p.add_argument("--caption", default=None)
    p.add_argument("--allow-unqualified", action="store_true",
                   help="Bypass the Codex-QA chokepoint. Only for legacy / manual sends. "
                        "Default behavior refuses sendVideo unless approval JSON status=qa_passed_codex.")
    args = p.parse_args()

    video = Path(args.video)
    if not video.exists():
        print(f"ERROR: video not found: {video}", file=sys.stderr)
        sys.exit(2)

    caption = args.caption or f"{args.project} — awaiting approval"
    try:
        state = send(args.project, video, caption, allow_unqualified=args.allow_unqualified)
    except RuntimeError as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        sys.exit(3)
    print(json.dumps(state, indent=2))


if __name__ == "__main__":
    main()
