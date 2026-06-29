#!/usr/bin/env python3
"""End-to-end orchestrator for series-video-producer.

Runs the 11 stages sequentially with checkpointing. Re-entrant: if a stage
already succeeded (state.json says 'done'), skip it unless --force. If a
stage fails, exit non-zero with the failure stage written to state.json so
a retry can resume from --from-stage.

Stages:
    1 intake         — read series bible, decide topic
    2 script         — draft narration to Episodes/<n>/script.md
    3 provision      — create series/episode + voice + aspect
    4 upload-script  — PUT script to project
    5 tts            — generate voiceover
    6 transcribe     — whisper
    7 align          — sentence timeline + dense resegment
    8 prompts        — per-segment 7-block prompts
    9 frames         — image generation + batch patch
    10 qa            — aspect + containment + border check, regen loop
    11 render-upload — final render, YouTube upload, state.md update

Usage:
    python run.py --series financebro --kind short --episode-num 3 \
                  --title "..." --auto-approve

    python run.py --project <id> --from-stage qa
    python run.py --project <id> --stage frames
    python run.py --series financebro --kind short --stop-after prompts

The agent layer (Claude Code or Agent SDK) should call this per-stage with
--stage to keep each LLM-heavy stage (script, prompts, QA review) under the
agent's own direction, while using the script for deterministic API work.
"""
from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

SKILL_ROOT = Path(__file__).parent.parent
STATE_ROOT = SKILL_ROOT / "state"
PIPELINE_ROOT = Path.home() / ".openclaw" / "$1,000,000 Pipeline"

STAGES = [
    "intake", "script", "provision", "upload-script", "tts",
    "transcribe", "align", "prompts", "frames", "qa", "render-upload",
    "await-approval",
]
# (codex-qa stage removed 2026-04-25 22:00 — Codex weekly limit unsustainable.)

SERIES_ALIASES = {
    "financebro": "Finance Bro",
    "finance_bro": "Finance Bro",
    "ceoanimated": "CEOANIMATED",
    "ceo": "CEOANIMATED",
    "constantly_unemployed": "Constantly Unemployed",
    "cu": "Constantly Unemployed",
    "constant_domination": "Constant Domination",
    "cd": "Constant Domination",
    "drstickmanreid": "Dr Stickman Reid",
    "dr_stickman_reid": "Dr Stickman Reid",
    "dr_reid": "Dr Stickman Reid",
}


def series_dir(series_id: str) -> Path:
    name = SERIES_ALIASES.get(series_id, series_id)
    return PIPELINE_ROOT / name


def state_dir(project_id: str) -> Path:
    d = STATE_ROOT / project_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_state(project_id: str) -> dict:
    f = state_dir(project_id) / "state.json"
    if not f.exists():
        return {"project_id": project_id, "stages": {}}
    return json.loads(f.read_text())


def write_state(project_id: str, st: dict) -> None:
    (state_dir(project_id) / "state.json").write_text(json.dumps(st, indent=2))


def mark_stage(project_id: str, stage: str, status: str, detail: dict | None = None) -> None:
    st = read_state(project_id)
    st["stages"][stage] = {
        "status": status,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **(detail or {}),
    }
    write_state(project_id, st)


def improvement_log(entry: dict) -> None:
    d = STATE_ROOT / "_global"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "improvement.jsonl").open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


PATTERN_LIB_DIR = (
    Path.home() / ".openclaw" / "$1,000,000 Pipeline" / "_shared" / "Prompt-Patterns"
)
PATTERN_LOOKUP_CLI = (
    Path.home()
    / ".openclaw"
    / "$1,000,000 Pipeline"
    / "_shared"
    / "scripts"
    / "pattern_lookup.py"
)


def _load_patterns_summary() -> dict:
    """Scan the prompt pattern library and return a compact summary.

    The agent drafting prompts uses this to know what patterns exist and how
    to query them. Keeps the actual bodies out of the stage return (too big);
    agent calls pattern_lookup.py to fetch bodies on demand.
    """
    if not PATTERN_LIB_DIR.exists():
        return {"available": False, "reason": f"library dir missing at {PATTERN_LIB_DIR}"}
    items = []
    for f in sorted(PATTERN_LIB_DIR.glob("*.md")):
        if f.name == "README.md":
            continue
        try:
            text = f.read_text()
            if not text.startswith("---"):
                continue
            end = text.find("\n---", 4)
            if end < 0:
                continue
            fm_block = text[4:end]
            fm = {}
            import re as _re

            for line in fm_block.splitlines():
                m = _re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line.rstrip())
                if not m:
                    continue
                fm[m.group(1)] = m.group(2).strip()
            items.append(
                {
                    "id": fm.get("id", f.stem),
                    "shot_type": fm.get("shot_type", ""),
                    "mood": fm.get("mood", ""),
                    "beat_role": fm.get("beat_role", ""),
                    "series": fm.get("series", ""),
                    "source": f"{fm.get('source_project','?')}/{fm.get('source_segment','?')}",
                }
            )
        except Exception:
            continue
    return {
        "available": True,
        "count": len(items),
        "lib_dir": str(PATTERN_LIB_DIR),
        "lookup_cli": str(PATTERN_LOOKUP_CLI),
        "patterns": items,
        "usage": (
            f"python '{PATTERN_LOOKUP_CLI}' --shot-type <X> --mood <Y> "
            "--series <SERIES> --top 3  # returns JSON with ready-to-adapt prompt bodies"
        ),
    }


# ---- Stages ---------------------------------------------------------------
# Deterministic stages call the API wrapper. LLM-heavy stages (script,
# prompts, intake) emit structured stub output the parent agent must fill
# before continuing — this keeps the skill composable with an agent loop
# without baking in a specific LLM client here.

FEEDBACK_LOOKUP_CLI = (
    Path.home()
    / ".openclaw"
    / "$1,000,000 Pipeline"
    / "_shared"
    / "scripts"
    / "feedback_lookup.py"
)


def _load_active_feedback(series_id_slug: str) -> dict:
    """Call feedback_lookup.py and return compact lesson lists for intake.

    Global + series-specific active lessons become load-bearing rules for
    this production. Failure to load is non-blocking; a missing feedback
    lookup just means no lessons to inject.
    """
    import subprocess as _sp
    if not FEEDBACK_LOOKUP_CLI.exists():
        return {"available": False, "reason": "feedback_lookup.py not found"}
    try:
        res = _sp.run(
            ["python3", str(FEEDBACK_LOOKUP_CLI),
             "--series", series_id_slug,
             "--status", "active",
             "--top", "15"],
            capture_output=True, text=True, timeout=30,
        )
        if res.returncode != 0:
            return {"available": False, "error": res.stderr.strip()[:400]}
        data = json.loads(res.stdout)
        data["available"] = True
        data["usage"] = (
            "These are load-bearing rules captured from prior reviewer QA. "
            "Apply every active lesson to this episode's planning. Do NOT "
            "repeat any listed mistake. When you finish this production, "
            "any NEW drift the reviewer flags gets captured via log_feedback.py "
            "so the next run inherits it too."
        )
        return data
    except Exception as e:
        return {"available": False, "error": str(e)[:200]}


def stage_intake(args) -> dict:
    """Read series bible + state.md. Returns a stub manifest for the agent
    to complete. Writes nothing to the wm app yet. Injects active feedback
    lessons from the vault Feedback/ folders so rules reinforce themselves
    without requiring the reviewer to re-give the same QA each run."""
    sd = series_dir(args.series)
    if not sd.exists():
        raise SystemExit(f"series dir not found: {sd}")
    bible = (sd / "CLAUDE.md").read_text() if (sd / "CLAUDE.md").exists() else ""
    state = (sd / "state.md").read_text() if (sd / "state.md").exists() else ""
    feedback = _load_active_feedback(args.series)
    manifest = {
        "series_dir": str(sd),
        "series_id_slug": args.series,
        "kind": args.kind,
        "episode_num": args.episode_num,
        "suggested_title": args.title,
        "aspect": "9:16" if args.kind == "short" else "16:9",
        "bible_bytes": len(bible),
        "state_md_bytes": len(state),
        "active_feedback": feedback,
        "next_agent_action": (
            "Read CLAUDE.md + state.md + Series Description/*.md in series_dir, "
            "confirm episode_num is not already shipped, pick topic that matches "
            "Retention DNA, then call run.py with --stage script. IMPORTANT: "
            "every lesson in active_feedback.global_lessons and "
            "active_feedback.series_lessons is a rule — apply to this production "
            "or the reviewer will have to flag it again."
        ),
    }
    return manifest


def stage_script(args) -> dict:
    """Script drafting is LLM work — skill can't do it without the agent.
    The agent reads prompts/script-*.md and the series framework, drafts
    the script, writes to Episodes/EP###_slug/script.md, then re-runs with
    --stage provision."""
    return {
        "next_agent_action": (
            "Draft script per series Script/Shorts Framework. Write to "
            "Episodes/<EP|SHORT>###_<slug>/script.md in the series dir. "
            "Counts: longform 1800-2000 words; shorts 125-150 words. "
            "Cite >=3 sources in research.md. Then re-run --stage provision "
            "with --script-file pointing at script.md."
        ),
    }


def stage_provision(args) -> dict:
    # Series id in the app is the lowercase/underscore slug.
    sid = args.series
    ep = api.create_episode(sid, args.episode_num, args.title, args.aspect)
    pid = ep.get("project_id") or ep.get("id") or (ep.get("episode") or {}).get("id")
    if not pid:
        raise SystemExit(f"create_episode returned no project_id: {ep}")
    api.patch_meta(pid, {"aspect": args.aspect})
    if args.voice_id:
        api.set_voice(pid, args.voice_id, args.voice_name or args.voice_id)
    mark_stage(pid, "provision", "done", {"project_id": pid, "aspect": args.aspect})
    return {"project_id": pid, "aspect": args.aspect}


def stage_upload_script(args) -> dict:
    script = Path(args.script_file).read_text()
    res = api.upload_script(args.project, script)
    mark_stage(args.project, "upload-script", "done", {"bytes": len(script)})
    return res


def stage_tts(args) -> dict:
    res = api.tts(args.project)
    mark_stage(args.project, "tts", "done", {"detail": res})
    return res


def stage_transcribe(args) -> dict:
    res = api.transcribe(args.project)
    if not res.get("total_words"):
        mark_stage(args.project, "transcribe", "failed", {"reason": "empty transcript"})
        raise SystemExit(f"transcribe empty — check voiceover: {res}")
    # Double-check full_text via /words (the bug we fixed earlier was that
    # /transcribe returns total_words but the rewrite flow reads full_text
    # from /words — verify both for future-proofing).
    w = api.words(args.project)
    if not (w.get("full_text") or "").strip():
        mark_stage(args.project, "transcribe", "failed", {"reason": "full_text missing"})
        raise SystemExit("words endpoint returned empty full_text — audio may be silent")
    mark_stage(args.project, "transcribe", "done", {
        "total_words": res.get("total_words"),
        "total_duration": res.get("total_duration"),
        "segments": res.get("segments"),
    })
    return res


def stage_align(args) -> dict:
    a = api.align(args.project)
    r = api.resegment(args.project, pause_thresh=args.pause_thresh)
    count = r.get("count") or 0
    # Adjust density for runtime band.
    duration = (api.bundle(args.project).get("meta") or {}).get("duration") or 0
    target_min = max(35, int(duration / 5.0)) if duration else 35
    if count < target_min and args.pause_thresh > 0.08:
        r = api.resegment(args.project, pause_thresh=0.10)
        count = r.get("count") or count
    mark_stage(args.project, "align", "done", {
        "sentence_count": a.get("count"),
        "dense_count": count,
        "pause_thresh_used": r.get("pause_thresh"),
    })
    return {"align": a, "resegment": r}


def stage_prompts(args) -> dict:
    """Prompts are LLM-generated per-segment by the agent. This stage
    accepts a prepared prompts-json file and bulk-pushes it. If no file
    provided, the stage returns the timeline for the agent to draft against,
    along with a summary of the prompt pattern library at
    $1M Pipeline/_shared/Prompt-Patterns/ so the agent can scaffold from
    battle-tested winners instead of drafting from prose rules."""
    if not args.prompts_json:
        tl = api.timeline(args.project)
        patterns_summary = _load_patterns_summary()
        return {
            "project_id": args.project,
            "timeline_segments": len(tl),
            "timeline_preview": [
                {"id": s["id"], "start": s.get("start"), "end": s.get("end"),
                 "narration": s.get("narration")}
                for s in tl
            ],
            "pattern_library": patterns_summary,
            "next_agent_action": (
                "For each timeline segment: (1) classify its intended shot_type "
                "(wide-establishing | still-life | medium-wide | medium | medium-close | "
                "extreme-close | over-the-shoulder | pov-through-object | title-card) and "
                "mood, (2) query the pattern library via "
                "`python '~/.openclaw/$1,000,000 Pipeline/_shared/scripts/pattern_lookup.py' "
                "--shot-type <X> --mood <Y> --series <SERIES> --top 3` to retrieve "
                "scaffolding prompts, (3) adapt the top-match verbatim — swap nouns, keep "
                "framing discipline + light source + Ken Burns directive + character "
                "description + NO-outer-matte clause. If no match scores >0.5, fall back to "
                "drafting from bible/framework. Write the full result as {seg_id: {prompt, "
                "narration}} JSON and re-run --stage prompts --prompts-json <path>."
            ),
        }
    data = json.loads(Path(args.prompts_json).read_text())
    res = api.set_prompts(args.project, data, replace=True)
    mark_stage(args.project, "prompts", "done", {"count": res.get("count")})
    return res


def stage_frames(args) -> dict:
    """Kick off generates for every segment that doesn't have a frame yet.
    Polls the returned response_url; patches the frame when ready.

    Phase 5c (2026-04-25): per-segment refs sidecar at
    state/<project>/refs.json takes precedence over protagonist-only refs.
    The sidecar maps {seg_id: [url, url, ...]} and is written by
    build_prompts_json.py from a hand-authored prompts.md. Without the
    sidecar, behaviour falls back to the legacy protagonist-only path.

    Phase 5f (2026-04-25): if a sidecar exists but a segment is missing
    from it, log a warning. If no sidecar exists at all and the project's
    series is in REGISTER_LOCKED_SERIES, fail rather than ship photoreal-
    risk renders.
    """
    bundle = api.bundle(args.project)
    aspect = (bundle.get("meta") or {}).get("aspect") or "9:16"
    tl = bundle.get("timeline") or []
    prompts = bundle.get("prompts") or {}
    pending = [s for s in tl if not s.get("frame_url") and s["id"] in prompts]
    if not pending:
        mark_stage(args.project, "frames", "done", {"generated": 0, "skipped_existing": len(tl)})
        return {"generated": 0, "total": len(tl)}

    # Phase 5c — load per-segment refs sidecar if present
    refs_sidecar_path = state_dir(args.project) / "refs.json"
    refs_map: dict[str, list[str]] = {}
    if refs_sidecar_path.exists():
        try:
            refs_map = json.loads(refs_sidecar_path.read_text())
            print(f"stage_frames: loaded refs sidecar with {len(refs_map)} entries from {refs_sidecar_path}")
        except Exception as e:
            print(f"stage_frames: refs sidecar parse error ({e}); falling back", file=sys.stderr)

    # Phase 5f — register-locked series must have a refs sidecar
    REGISTER_LOCKED_SERIES = {
        "constant_domination", "ceoanimated", "constantly_unemployed",
        "financebro", "drstickmanreid",
    }
    series_id = (bundle.get("meta") or {}).get("series_id") or ""
    series_norm = series_id.lower().replace(" ", "_")
    if series_norm in REGISTER_LOCKED_SERIES and not refs_map:
        msg = (f"stage_frames BLOCKED: project series='{series_id}' is register-locked "
               f"but no refs sidecar at {refs_sidecar_path}. Author prompts.md and run "
               f"build_prompts_json.py first. Bypassing this gate ships photoreal-risk frames "
               f"(see Constant Domination Feedback 2026-04-25-cd-photoreal-drift-on-ref-less-beats.md).")
        print(msg, file=sys.stderr)
        mark_stage(args.project, "frames", "blocked", {"reason": msg[:500]})
        return {"generated": 0, "blocked": True, "reason": msg}

    protagonist = (bundle.get("protagonist") or {}).get("image_url")
    refs_base = [protagonist] if protagonist else []
    generated = 0
    for seg in pending:
        sid = seg["id"]
        prompt = prompts[sid]["prompt"]
        # Phase 5c — per-seg refs override the protagonist-only base
        seg_refs = refs_map.get(sid)
        refs = seg_refs if seg_refs else refs_base
        if not seg_refs and refs_map:
            print(f"stage_frames: WARN segment {sid} missing from refs sidecar — using base refs",
                  file=sys.stderr)
        try:
            res = api.generate(prompt=prompt, aspect=aspect, reference_urls=refs)
            resp_url = res.get("response_url") or res.get("status_url")
            image_url = _poll_generate(resp_url) if resp_url else res.get("image_url")
            if image_url:
                api.patch_frame(args.project, sid, image_url, aspect=aspect)
                generated += 1
        except Exception as e:
            improvement_log({
                "ts": time.time(), "project_id": args.project, "seg_id": sid,
                "stage": "frames", "failure": str(e)[:300],
            })
    mark_stage(args.project, "frames", "done", {"generated": generated, "pending": len(pending),
                                                "refs_sidecar_used": bool(refs_map)})
    return {"generated": generated, "pending": len(pending),
            "refs_sidecar_used": bool(refs_map)}


def _poll_generate(status_url: str, max_seconds: int = 180) -> str | None:
    import urllib.request
    deadline = time.time() + max_seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(status_url, timeout=10) as r:
                data = json.loads(r.read().decode())
                img = (
                    (data.get("image") or {}).get("url")
                    or data.get("image_url")
                    or ((data.get("images") or [{}])[0] or {}).get("url")
                )
                if img:
                    return img
                if data.get("status") in {"FAILED", "ERROR"}:
                    return None
        except Exception:
            pass
        time.sleep(3)
    return None


def stage_qa(args) -> dict:
    # Delegates to qa.py so agents can invoke the QA step standalone.
    from qa import run_qa  # type: ignore
    report = run_qa(args.project, auto_regen=not args.no_regen, max_retries=args.qa_retries)
    mark_stage(args.project, "qa", "done", {"summary": report["summary"]})
    return report


def stage_render_upload(args) -> dict:
    r = api.render(args.project)
    meta = {"title": args.title or "", "description": args.description or "",
            "tags": args.tags or "", "kind": "shorts" if args.kind == "short" else "longform"}
    u = api.upload_youtube(args.project, meta) if args.upload else {"skipped": True}
    mark_stage(args.project, "render-upload", "done",
               {"render": r, "upload": u})
    return {"render": r, "upload": u}


def stage_await_approval(args) -> dict:
    """Dispatch the rendered MP4 to Telegram with Approve/Deny buttons and exit.

    Expects `args.video` (path to the clean rendered MP4) or falls back to
    looking up the most recent MP4 under ~/Videos/<series>/ by project slug.
    The approval-service.py daemon handles the callback; on approve it spawns
    generate_metadata.py and the pipeline can be re-invoked with
    --stage upload-youtube (which reads the newly-generated metadata.json).
    """
    scripts_dir = Path(__file__).parent
    overlay = scripts_dir / "overlay_beat_numbers.py"
    sender = scripts_dir / "send_for_approval.py"

    # Resolve input video
    video = getattr(args, "video", None) or getattr(args, "input_video", None)
    if not video:
        # Try to find the most recent MP4 named like the project_id under ~/Videos
        home_videos = Path.home() / "Videos"
        candidates = sorted(
            home_videos.rglob(f"*{args.project.split('__')[-1].split('_', 1)[-1]}*.mp4"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            video = str(candidates[0])
    if not video:
        return {
            "project_id": args.project,
            "error": "no rendered MP4 found. Pass --video <path> or verify render-upload stage.",
            "next_agent_action": "locate the rendered MP4 and re-run --stage await-approval --video <path>",
        }

    # Overlay beat numbers
    out_dir = Path(video).parent / "_for_approval"
    out_dir.mkdir(parents=True, exist_ok=True)
    numbered = out_dir / f"{Path(video).stem}_numbered{Path(video).suffix}"
    atempo = float(getattr(args, "atempo", 1.0) or 1.0)

    import subprocess as _sp
    _sp.run(
        ["python3", str(overlay),
         "--project", args.project,
         "--input", str(video),
         "--output", str(numbered),
         "--atempo", str(atempo)],
        check=True,
    )

    caption = getattr(args, "caption", None) or f"{args.project} — awaiting approval"

    # Send to Telegram with inline keyboard
    proc = _sp.run(
        ["python3", str(sender),
         "--project", args.project,
         "--video", str(numbered),
         "--caption", caption],
        capture_output=True, text=True, check=True,
    )
    state = json.loads(proc.stdout)
    mark_stage(args.project, "await-approval", "pending",
               {"numbered_mp4": str(numbered), "telegram_message_id": state.get("telegram_message_id")})
    return {
        "project_id": args.project,
        "status": "pending",
        "numbered_mp4": str(numbered),
        "telegram_message_id": state.get("telegram_message_id"),
        "next_agent_action": (
            "Approval dispatched to Telegram. Pipeline will resume on ✅ approve callback "
            "(approval-service.py spawns generate_metadata.py; then re-invoke this skill "
            "with --stage upload-youtube). On ❌ deny, pipeline is paused — make manual "
            "changes and re-run from the appropriate stage."
        ),
    }


# ---- Driver ---------------------------------------------------------------

STAGE_FNS = {
    "intake": stage_intake,
    "script": stage_script,
    "provision": stage_provision,
    "upload-script": stage_upload_script,
    "tts": stage_tts,
    "transcribe": stage_transcribe,
    "align": stage_align,
    "prompts": stage_prompts,
    "frames": stage_frames,
    "qa": stage_qa,
    "render-upload": stage_render_upload,
    "await-approval": stage_await_approval,
}


def run_single(args, stage: str) -> dict:
    print(f"\n=== stage: {stage} ===", file=sys.stderr)
    fn = STAGE_FNS[stage]
    return fn(args)


def run_many(args, start: str, stop: str | None) -> dict:
    results: dict = {}
    started = False
    for s in STAGES:
        if s == start:
            started = True
        if not started:
            continue
        results[s] = run_single(args, s)
        if stop and s == stop:
            break
    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--series")
    p.add_argument("--kind", choices=("long", "short"), default="short")
    p.add_argument("--episode-num", type=int)
    p.add_argument("--title", default="")
    p.add_argument("--description", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--aspect", default=None)
    p.add_argument("--voice-id", default="")
    p.add_argument("--voice-name", default="")
    p.add_argument("--script-file", default="")
    p.add_argument("--prompts-json", default="")
    p.add_argument("--project", default="")
    p.add_argument("--stage", choices=STAGES)
    p.add_argument("--from-stage", choices=STAGES)
    p.add_argument("--stop-after", choices=STAGES)
    p.add_argument("--auto-approve", action="store_true")
    p.add_argument("--pause-thresh", type=float, default=0.15)
    p.add_argument("--qa-retries", type=int, default=3)
    p.add_argument("--no-regen", action="store_true")
    p.add_argument("--upload", action="store_true", default=False)
    p.add_argument("--video", default=None,
                   help="path to rendered MP4 (for --stage await-approval)")
    p.add_argument("--caption", default=None,
                   help="Telegram caption override (for --stage await-approval)")
    p.add_argument("--atempo", type=float, default=1.0,
                   help="atempo factor used in render (e.g., 1.045); overlays re-sync with this")
    args = p.parse_args()

    if args.aspect is None:
        args.aspect = "9:16" if args.kind == "short" else "16:9"

    if args.stage:
        out = run_single(args, args.stage)
    elif args.from_stage:
        out = run_many(args, args.from_stage, args.stop_after)
    else:
        out = run_many(args, "intake", args.stop_after)

    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
