#!/usr/bin/env python3
"""Generate YouTube title + description + tags for an approved project.

Reads the locked script, series bible, and DISTRIBUTION.md. Calls the Claude
API (claude-sonnet-4-6) with prompt caching on the bible + distribution rules
so repeat generations within the same series run cheaply. Writes metadata to:

  - ~/.openclaw/approvals/<project_id>.json  (merged into the approval record)
  - ~/.openclaw/$1,000,000 Pipeline/<Series>/Episodes/<slug>/metadata.json

Triggered by approval-service.py on ✅ Approve. Can also be run manually:
    python generate_metadata.py --project ceoanimated__short001_upstairs
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path


ENV_FILE = Path.home() / ".openclaw" / ".env"
PIPELINE_ROOT = Path.home() / ".openclaw" / "$1,000,000 Pipeline"
APPROVALS_DIR = Path.home() / ".openclaw" / "approvals"
DISTRIBUTION_MD = PIPELINE_ROOT / "DISTRIBUTION.md"

SERIES_DIR_BY_ID = {
    "ceoanimated": "CEOANIMATED",
    "financebro": "Finance Bro",
    "constantly_unemployed": "Constantly Unemployed",
    "constant_domination": "Constant Domination",
    "drstickmanreid": "Dr Stickman Reid",
}


def _load_env() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY") and ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith("ANTHROPIC_API_KEY=") and "ANTHROPIC_API_KEY" not in os.environ:
                os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip()
                break


def parse_project_id(pid: str) -> tuple[str, str]:
    """Return (series_id, episode_slug) from a project ID.

    Project IDs look like:
      ceoanimated__ep001_the_premise
      ceoanimated_short001_ballot_pen
      constantly_unemployed__short003_v2_standup
    """
    for sid in SERIES_DIR_BY_ID:
        if pid.startswith(f"{sid}__"):
            return sid, pid[len(sid) + 2 :]
        if pid.startswith(f"{sid}_"):
            return sid, pid[len(sid) + 1 :]
    raise ValueError(f"cannot parse series from project_id={pid}")


def find_episode_dir(series_dir: Path, slug: str) -> Path | None:
    """Slug like 'ep001_the_premise' or 'short001_ballot_pen_upstairs'.

    Episode folders live at Episodes/<slug> for long-forms and
    Episodes/Shorts/<slug> for shorts. Match is case-insensitive (folder names
    often use uppercase `SHORT001` / `EP001`).
    """
    slug_l = slug.lower()
    # Strip trailing decorators so the core matches base folder names
    core = slug_l
    for suffix in ["_v2", "_remake", "_recut", "_upstairs", "_companion"]:
        if core.endswith(suffix):
            core = core[: -len(suffix)]

    for parent in (series_dir / "Episodes", series_dir / "Episodes" / "Shorts"):
        if not parent.exists():
            continue
        for d in parent.iterdir():
            if not d.is_dir():
                continue
            name_l = d.name.lower()
            if name_l == slug_l or name_l == core or name_l.startswith(core):
                return d
    return None


def anthropic_call(system: list[dict], messages: list[dict], model: str = "claude-sonnet-4-6") -> str:
    """Minimal Anthropic Messages API call with prompt caching on system."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY missing")
    body = {
        "model": model,
        "max_tokens": 2048,
        "temperature": 0.3,
        "system": system,
        "messages": messages,
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        resp = json.loads(r.read())
    chunks = resp.get("content", [])
    return "".join(c.get("text", "") for c in chunks if c.get("type") == "text")


def generate(project: str) -> dict:
    _load_env()
    series_id, slug = parse_project_id(project)
    series_dir = PIPELINE_ROOT / SERIES_DIR_BY_ID[series_id]
    bible_path = next(series_dir.glob("Series Description/*Series Bible.md"))
    distribution_md = DISTRIBUTION_MD.read_text() if DISTRIBUTION_MD.exists() else ""
    bible = bible_path.read_text()

    ep_dir = find_episode_dir(series_dir, slug)
    if not ep_dir:
        raise RuntimeError(f"episode folder not found for slug={slug} under {series_dir}/Episodes/")
    script_path = ep_dir / "script.md"
    if not script_path.exists():
        raise RuntimeError(f"script.md missing at {script_path}")
    script = script_path.read_text()

    # Decide kind (long vs short) by path
    is_short = ep_dir.parent.name == "Shorts"
    kind_hint = (
        "YouTube Short (≤60s, 9:16 portrait). Title ≤45 chars, punchy, hook-forward. "
        "Description 100–200 words, 2–3 bullet beats."
        if is_short
        else "YouTube long-form (8–10 min, 16:9). Title ≤65 chars, informative hook. "
        "Description 300–500 words, 3–5 bullet beats + time-code-free bullets."
    )

    # Cache the bible + DISTRIBUTION on the system block
    system = [
        {
            "type": "text",
            "text": (
                "You generate YouTube metadata (title, description, tags) for a scripted video series.\n"
                "You MUST stay inside the series bible's voice and follow DISTRIBUTION.md's CTA/UTM rules exactly.\n\n"
                f"=== SERIES BIBLE for {SERIES_DIR_BY_ID[series_id]} ===\n{bible}\n\n"
                f"=== DISTRIBUTION.md (CTA + UTM rules across all series) ===\n{distribution_md}"
            ),
            "cache_control": {"type": "ephemeral"},
        }
    ]

    user = (
        f"Project: {project}\n"
        f"Kind: {'short' if is_short else 'long-form'}\n"
        f"Episode folder: {ep_dir.name}\n\n"
        f"{kind_hint}\n\n"
        "Write metadata for this video. Return ONLY a JSON object with keys:\n"
        '  "title": string\n'
        '  "description": string (multi-line, includes Claritybooks UTM link per DISTRIBUTION.md rules)\n'
        '  "tags": list of 10-15 strings (YouTube searchable, not hashtags)\n'
        "No markdown, no prose outside the JSON.\n\n"
        "Use the series' exact narrator voice. Match the series' CTA-surface rules: some series\n"
        "allow in-description CTAs only, some put them in pinned comments, some end-card only.\n"
        f"The UTM link format uses utm_medium = the series slug in DISTRIBUTION.md.\n\n"
        f"=== SCRIPT (locked narration) ===\n{script}"
    )

    text = anthropic_call(system, [{"role": "user", "content": user}])

    # Parse JSON — tolerate leading/trailing whitespace or code fences
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    metadata = json.loads(text)
    metadata["project_id"] = project
    metadata["series_id"] = series_id
    metadata["episode_slug"] = slug
    metadata["is_short"] = is_short
    metadata["generated_at"] = int(time.time())
    metadata["model"] = "claude-sonnet-4-6"

    # Persist to episode folder
    (ep_dir / "metadata.json").write_text(json.dumps(metadata, indent=2))

    # Merge into approval state if present
    APPROVALS_DIR.mkdir(parents=True, exist_ok=True)
    state_path = APPROVALS_DIR / f"{project}.json"
    if state_path.exists():
        state = json.loads(state_path.read_text())
    else:
        state = {"project_id": project, "status": "approved"}
    state["metadata"] = metadata
    state_path.write_text(json.dumps(state, indent=2))

    return metadata


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    args = p.parse_args()

    try:
        m = generate(args.project)
        print(json.dumps(m, indent=2))
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
