#!/usr/bin/env python3
"""Force-regenerate every frame in a project using the per-segment refs
sidecar at state/<project>/refs.json.

Bypasses stage_frames' 'skip if frame_url exists' guard so a v2 → v3
re-render can overwrite all 20-21 existing frames.

Phase 9 (2026-04-25): generates 2-3 visual variations per beat (group of
adjacent segments that share the same prompt + refs) and distributes them
round-robin across the beat's segments. Adjacent segments alternate
variations so the cut reads as motion within a beat instead of one frozen
image. Locks continuity (same plate, same character ref, same locked
props, same lighting) but varies framing scale / camera angle / focal
detail per the appended Variation N suffix.

Phase 10b extension: reads state/<project>/regen_queue.json if present
and only regenerates the seg_ids listed (Codex QA gate writes this when
specific frames need rework).

Usage:
  python regen_with_refs.py --project <id> [--seg VO_007] [--dry-run]
                             [--no-variations] [--from-queue]
"""
from __future__ import annotations
import argparse, json, math, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

SKILL_ROOT = Path(__file__).parent.parent
STATE_ROOT = SKILL_ROOT / "state"

# Variation suffixes appended to the prompt — each shifts ONE camera
# parameter (zoom / angle) while explicitly locking ALL props, characters,
# lighting, and composition. The Phase 9 first cut used loose "wider /
# tighter framing" language and Grok took it as license to also shift the
# phone model, watch strap, and room geometry — Codex caught this on the
# v4 cut. Strict lock language below.
LOCK_CLAUSE = (
    " STRICT LOCK: do NOT change any prop on screen, do NOT change any "
    "character's clothing or face or build, do NOT change the room geometry "
    "or window shape or lamp shape, do NOT change the lighting setup or "
    "color temperature. ONLY change the camera framing as instructed."
)
VARIATIONS = [
    "",  # variation 0 = unmodified canonical prompt
    " Variation: same scene, dolly the camera in 10 percent (push in slightly), same composition." + LOCK_CLAUSE,
    " Variation: same scene, dolly the camera out 10 percent (pull back slightly), same composition." + LOCK_CLAUSE,
    " Variation: same scene, rotate the camera 5 degrees to the right around the focal point, same composition." + LOCK_CLAUSE,
]


def poll(status_url: str, max_seconds: int = 240) -> str | None:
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


def group_into_beats(targets: list[dict], prompts: dict, refs_map: dict) -> list[list[dict]]:
    """Walk targets in order; group consecutive segments that share the
    same (prompt, refs) into beat-buckets. Returns list of beat-buckets,
    each bucket is a list of segment dicts."""
    beats: list[list[dict]] = []
    current: list[dict] = []
    current_key: str | None = None
    for seg in targets:
        sid = seg["id"]
        if sid not in prompts:
            continue
        key = json.dumps({"p": prompts[sid]["prompt"], "r": refs_map.get(sid, [])}, sort_keys=True)
        if key != current_key and current:
            beats.append(current)
            current = []
        current.append(seg)
        current_key = key
    if current:
        beats.append(current)
    return beats


def variations_for_beat_size(n: int, no_variations: bool) -> int:
    """How many distinct frames to generate for a beat of N segments."""
    if no_variations:
        return 1
    if n <= 1:
        return 1
    if n <= 3:
        return 2
    if n <= 6:
        return 3
    return min(4, len(VARIATIONS))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--seg", default=None, help="Only regen this seg_id")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-variations", action="store_true",
                   help="Disable in-beat variation; one image per beat (legacy v3 behavior)")
    p.add_argument("--from-queue", action="store_true",
                   help="Only regen seg_ids listed in state/<project>/regen_queue.json (Codex gate)")
    args = p.parse_args()

    refs_path = STATE_ROOT / args.project / "refs.json"
    if not refs_path.exists():
        sys.exit(f"No refs sidecar at {refs_path}")
    refs_map = json.loads(refs_path.read_text())

    queue_filter: set[str] | None = None
    queue_hints: dict[str, str] = {}  # seg_id → Codex's regen_hint
    if args.from_queue:
        qpath = STATE_ROOT / args.project / "regen_queue.json"
        if not qpath.exists():
            sys.exit(f"--from-queue: no regen queue at {qpath}")
        queue = json.loads(qpath.read_text())
        items = queue.get("items", [])
        queue_filter = set(entry["seg_id"] for entry in items)
        # Map seg_id → regen_hint (also propagate to all segs in same beat)
        # Codex flags one seg per beat; we want the hint applied to every seg
        # in that beat so all variations carry the patch.
        for entry in items:
            if entry.get("regen_hint"):
                queue_hints[entry["seg_id"]] = entry["regen_hint"]
        print(f"Queue filter: {len(queue_filter)} seg_ids from {qpath}")
        if queue_hints:
            print(f"Queue hints: {len(queue_hints)} regen hints to apply")

    bundle = api.bundle(args.project)
    aspect = (bundle.get("meta") or {}).get("aspect") or "9:16"
    tl = bundle.get("timeline") or []
    prompts = bundle.get("prompts") or {}

    targets = []
    for s in tl:
        if args.seg is not None and s["id"] != args.seg:
            continue
        if queue_filter is not None and s["id"] not in queue_filter:
            continue
        targets.append(s)
    print(f"Project {args.project}: {len(targets)} segments to regen (aspect={aspect})")

    beats = group_into_beats(targets, prompts, refs_map)
    print(f"Grouped into {len(beats)} beats:")
    for i, b in enumerate(beats):
        seg_ids = [s["id"] for s in b]
        n_var = variations_for_beat_size(len(b), args.no_variations)
        print(f"  Beat {i+1}: {len(b)} segs ({seg_ids[0]}…{seg_ids[-1]}) → {n_var} variations")

    generated = 0
    reused = 0
    errors = 0

    for beat_idx, beat_segs in enumerate(beats):
        if not beat_segs:
            continue
        # Resolve canonical prompt + refs from the first segment in the beat
        first_sid = beat_segs[0]["id"]
        canonical_prompt = prompts[first_sid]["prompt"]
        canonical_refs = refs_map.get(first_sid, [])
        n_variations = variations_for_beat_size(len(beat_segs), args.no_variations)

        # Codex regen hint for this beat (if any of its segs are in the queue)
        beat_hint = next((queue_hints[s["id"]] for s in beat_segs if s["id"] in queue_hints), "")

        # Generate the N variation images for this beat
        variation_urls: list[str] = []
        for v in range(n_variations):
            var_prompt = canonical_prompt + VARIATIONS[v]
            if beat_hint:
                var_prompt += f" CRITICAL FIX (Codex QA gate): {beat_hint}."
            if args.dry_run:
                print(f"  DRY beat {beat_idx+1} var {v+1}: {len(var_prompt)} chars, {len(canonical_refs)} refs")
                variation_urls.append(f"<dry_run_var_{v}>")
                continue
            try:
                res = api.generate(prompt=var_prompt, aspect=aspect, reference_urls=canonical_refs)
                resp_url = res.get("response_url") or res.get("status_url")
                url = poll(resp_url) if resp_url else res.get("image_url")
                if not url:
                    errors += 1
                    print(f"  ERROR beat {beat_idx+1} var {v+1}: no URL returned")
                    continue
                variation_urls.append(url)
                generated += 1
                print(f"  OK beat {beat_idx+1} var {v+1} → {url[:70]}")
            except Exception as e:
                errors += 1
                print(f"  ERROR beat {beat_idx+1} var {v+1}: {str(e)[:200]}")
            time.sleep(0.5)

        if not variation_urls:
            print(f"  SKIP beat {beat_idx+1}: no variation URLs available")
            continue

        # Distribute variations round-robin across beat segments. Adjacent
        # segments alternate variations so the cut reads as motion.
        for i, seg in enumerate(beat_segs):
            sid = seg["id"]
            url = variation_urls[i % len(variation_urls)]
            if args.dry_run:
                print(f"    DRY {sid} ← var {(i % len(variation_urls)) + 1}")
                continue
            api.patch_frame(args.project, sid, url, aspect=aspect)
            if i >= n_variations:
                reused += 1
            print(f"    {sid} ← var {(i % len(variation_urls)) + 1}")

    print(f"\nDone. generated={generated} reused={reused} errors={errors}")


if __name__ == "__main__":
    main()
