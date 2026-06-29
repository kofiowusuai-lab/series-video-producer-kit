#!/usr/bin/env python3
"""Claude-vision review loop for generated frames.

Inspired by github.com/hamelsmu/claude-review-loop — the philosophy (fail-open,
markdown feedback, state machine) is copied; the mechanism is a single
Anthropic API call per iteration rather than a Codex multi-agent dance.

Flow per frame:
    for attempt in 1..MAX_ITERATIONS:
        Claude vision review (image + original prompt + checklist)
        if reviewer.overall_pass: break
        apply fix_deltas to prompt
        regenerate via api.generate / api.generate_video
    log to improvement.jsonl; patch final frame_url on timeline

Budget:
    --max-usd cap per run (default $0.50). If the running cost crosses the cap,
    the loop stops reviewing (accept remaining frames as-is) but the rest of
    the pipeline proceeds. Cost is billed from Claude's token usage at the
    model's published rates.

Fail-open (hamelsmu dogma):
    If ANTHROPIC_API_KEY is missing, if the API 5xx's, if Claude times out,
    if the tool-use response is malformed — log and accept the current frame.
    A broken reviewer must never block the render.

Model:
    claude-sonnet-4-6 (vision + tool_use + prompt caching). Adequate for the
    checklist; Opus is overkill at 5x the cost for this deterministic grading
    task.

Usage:
    python vision_qa.py --project <id>
    python vision_qa.py --project <id> --seg VO_005
    python vision_qa.py --project <id> --max-iters 3 --max-usd 0.50
    python vision_qa.py --project <id> --dry-run     # review only, no regen

Requires: anthropic>=0.40. Pillow optional (used for pre-fetch thumbnails).
"""
from __future__ import annotations
import argparse, base64, io, json, os, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

if not os.environ.get("ANTHROPIC_API_KEY"):
    _envf = Path.home() / ".openclaw" / ".env"
    if _envf.exists():
        for _line in _envf.read_text().splitlines():
            if _line.startswith("ANTHROPIC_API_KEY=") and "ANTHROPIC_API_KEY" not in os.environ:
                os.environ["ANTHROPIC_API_KEY"] = _line.split("=", 1)[1].strip()
                break

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402

try:
    import anthropic  # type: ignore
    _HAVE_SDK = True
except Exception:
    _HAVE_SDK = False

try:
    import imagehash  # type: ignore
    from PIL import Image as _PILImage  # noqa: F401
    _HAVE_PHASH = True
except Exception:
    _HAVE_PHASH = False

MODEL = "claude-sonnet-4-6"
# Sonnet 4.6 pricing (USD per million tokens). Update if it shifts.
PRICE_IN = 3.00 / 1_000_000
PRICE_OUT = 15.00 / 1_000_000
PRICE_CACHE_WRITE = 3.75 / 1_000_000
PRICE_CACHE_READ = 0.30 / 1_000_000

MAX_IMAGE_BYTES = 3500 * 1024  # ~3.5MB raw; base64 overhead (1.33x) keeps us under Anthropic's 5MB inline cap

# Adjacent-frame repetition detector. Perceptual hash (pHash) in a 64-bit space;
# Hamming distance <= ADJACENCY_THRESHOLD means the two frames are visually
# near-identical. Default 10/64 bits catches the CU SHORT003 failure mode
# (4 copies of the same empty desk) without false-positiving legitimate
# cinematographer coverage (same room, shifted camera / scale / subject).
ADJACENCY_THRESHOLD = 10

ADJACENCY_FIX_DELTA = (
    "ADJACENCY FIX — this beat rendered too similar to the previous beat. "
    "Force visual variation: shift at LEAST TWO of (a) camera angle "
    "(OTS / low / high / wide / ECU), (b) framing scale, (c) focal subject "
    "or on-frame element, (d) lighting or time-of-day cue. Adjacent beats "
    "must read as cinematographer coverage — each frame develops the last, "
    "never a still image with changing voiceover. Do not render the same "
    "composition twice in a row."
)

# Structured output contract — the reviewer calls this tool once per frame.
REVIEW_TOOL = {
    "name": "report_frame_qa",
    "description": (
        "Report the QA verdict for the generated frame. Call exactly once. "
        "Every check must be evaluated. overall_pass is true only when ALL "
        "hard gates (aspect_match, no_outer_matte, no_face_dots) pass."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "checks": {
                "type": "object",
                "properties": {
                    "aspect_match": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                    "full_bleed": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                    "no_outer_matte": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                    "no_face_dots": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                    "subject_contained": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                    "style_on_model": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                    "caption_safe_zone": {
                        "type": "object",
                        "properties": {
                            "pass": {"type": "boolean"},
                            "note": {"type": "string"},
                        },
                        "required": ["pass", "note"],
                    },
                },
                "required": [
                    "aspect_match", "full_bleed", "no_outer_matte",
                    "no_face_dots", "subject_contained",
                    "style_on_model", "caption_safe_zone",
                ],
            },
            "fix_deltas": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Short, imperative instructions to apply to the prompt "
                    "before the next regen. Each string is a single tight "
                    "directive like 'append to STYLE: no outer matte, "
                    "edge-to-edge bleed'. Empty if overall_pass is true."
                ),
            },
            "recommend_engine": {
                "type": "string",
                "enum": ["keep", "switch_to_flux", "switch_to_grok"],
                "description": (
                    "Engine hint for the next regen. 'keep' is the default. "
                    "Recommend switch_to_flux when aspect_match fails — Flux "
                    "respects the 9:16 preset. Recommend switch_to_grok only "
                    "if Flux lost character identity."
                ),
            },
            "overall_pass": {"type": "boolean"},
        },
        "required": ["checks", "fix_deltas", "recommend_engine", "overall_pass"],
    },
}

# Per-series style register passed into the SYSTEM_PROMPT for `style_on_model`
# checks. Pre-fix this was hardcoded to Finance Bro's editorial-illustration +
# stick-figure host, which leaked into other series' reviews and caused the
# reviewer to issue Finance-Bro palette deltas (electric-blue / midnight-navy)
# on CEO frames whose canonical register is criminal-drama chiaroscuro. Add a
# new entry here when a new series is onboarded.
SERIES_STYLE = {
    "ceoanimated": {
        "name": "CEOANIMATED",
        "style_on_model": (
            "matches CEOANIMATED register: cinematic editorial anime, criminal-drama "
            "chiaroscuro palette (deep blacks, mahogany / brass / oxblood accents, "
            "warm tungsten + cold daylight contrast), painterly textures, Riley as "
            "slim Black male protagonist on-model per Protagonist PNG (wedding ring, "
            "luxury watch, plain metal signet rings). NOT photoreal, NOT bobble-head "
            "cartoon, NOT Finance Bro stick-figure register."
        ),
        "host_face": (
            "Riley renders as a real anime face — defined eyes, eyebrows, jawline. "
            "Do NOT apply stick-figure / dot-eye / face-dot rules — those are Finance "
            "Bro only. Allowed: any cel-shaded anime facial detail consistent with "
            "the protagonist reference."
        ),
    },
    "constant_domination": {
        "name": "Constant Domination",
        "style_on_model": (
            "matches Constant Domination register: PE/IB power-drama documentary, "
            "muted finance-world palette (charcoal, navy, oxford-blue, brass, "
            "warm low-key office lighting), Marcus rendered face-obscured per CD "
            "rule (ECU-only fragments, mid-ground blur, OTS, never full face). "
            "NOT Finance Bro stick-figure register."
        ),
        "host_face": (
            "Marcus is RARELY shown full-face — when he appears it is usually a "
            "fragment (hand, signet ring, watch wrist, OTS shoulder, profile) or "
            "redeye / mid-ground blur. Do NOT apply stick-figure / dot-eye rules."
        ),
    },
    "constantly_unemployed": {
        "name": "Constantly Unemployed",
        "style_on_model": (
            "matches CU register: cinematic editorial anime, deadpan-comedy "
            "palette (cool fluorescents, golden-hour warm bedroom, cool office "
            "blues), Kody on-model per Protagonist PNG (Black teen, dark mid-length "
            "dreadlocks, dark Nike camo tech fleece hoodie + matching joggers). "
            "Saitama-deadpan invariant: Kody never performs, the world cracks "
            "around him. NOT Finance Bro stick-figure register."
        ),
        "host_face": (
            "Kody renders as a cel-shaded anime face — defined eyes, eyebrows, "
            "calm flat expression. Do NOT apply stick-figure / dot-eye / face-dot "
            "rules — those are Finance Bro only."
        ),
    },
    "drstickmanreid": {
        "name": "Dr Stickman Reid",
        "style_on_model": (
            "matches Dr Reid register: bald stick-figure on white seamless, "
            "two black dot-eyes only, NO defined face / NO hair / NO cel-shading. "
            "Background is always pure white (#FFFFFF) seamless. Diagram-style "
            "props are line-art only. Hard reject: any hair, any cel-shaded face, "
            "any colored background."
        ),
        "host_face": (
            "Dr Reid host has a smooth bald head with TWO black dot-eyes only. "
            "NO hair, NO mouth, NO defined facial features. Stippling / freckles "
            "/ shading on the head is a hard reject."
        ),
    },
    "financebro": {
        "name": "Finance Bro",
        "style_on_model": (
            "matches Finance Bro register: midnight-navy + electric-blue accents, "
            "editorial illustration, stick-figure host in charcoal suit with "
            "electric-blue tie. NOT cartoonish bobble-head, NOT photoreal, NOT "
            "cel-shaded anime."
        ),
        "host_face": (
            "Finance Bro host has a smooth WHITE face. NO stippling, freckles, "
            "dot-texture, or shaded speckle around the mouth or cheeks. The only "
            "face marks allowed are two dot-eyes and a curved half-smile."
        ),
    },
}

GENERIC_STYLE = {
    "name": "Generic",
    "style_on_model": (
        "matches the series style established by its bible. Reviewer should "
        "default to permissive when the series register is unknown — only flag "
        "egregious mismatches (e.g. photoreal where the bible asks for animation)."
    ),
    "host_face": (
        "No host-face constraint defined for this series. Default to permissive."
    ),
}


def build_system_prompt(series_id: 'str | None') -> str:
    s = SERIES_STYLE.get((series_id or "").lower()) or GENERIC_STYLE
    return f"""\
You are the QA reviewer for a series-specific short-video pipeline. The frame
under review belongs to series: {s['name']}. You grade one frame at a time
against a fixed checklist and return the verdict via the report_frame_qa tool.
Be strict: if any hard gate fails, overall_pass is false.

HARD GATES (must all pass for overall_pass=true):
 - aspect_match      — the image's pixel w:h matches the requested aspect within 20%.
                        Landscape in a portrait slot is a hard fail.
 - no_outer_matte    — no paper-matte, no polaroid border, no white frame around
                        the scene. Scene content reaches every edge of the image.
 - no_face_dots      — series-specific host-face check: {s['host_face']}

SOFT CHECKS:
 - full_bleed        — composition bleeds to all 4 edges, no internal letterbox.
 - subject_contained — every named subject is fully inside the frame, not cropped
                        by any edge, with visible margin for Ken Burns motion.
 - style_on_model    — {s['style_on_model']}
 - caption_safe_zone — the bottom ~20% is relatively clean (no subject crowding)
                        so burned-in captions stay legible.

When you return fix_deltas, be surgical: each string is a single directive that
will be appended to the prompt. Example: "append to SCENE: full-bleed edge-to-edge,
no outer paper matte" OR "append to HOST: <series-specific host directive>".
Do not rewrite the whole prompt — only the deltas. Critically, do NOT propose
fix_deltas that would push the frame toward a DIFFERENT series' register
(e.g. don't ask a CEOANIMATED frame for "electric-blue tie" — that is Finance
Bro language). The series for THIS frame is {s['name']} — keep all deltas
inside that register.

Prompt caching note: the system prompt + tool schema is cached 5-minute-ephemeral,
so subsequent reviews in this run reuse the cached prefix at 1/10th the cost.
"""


# Default SYSTEM_PROMPT (no series context) — kept for backwards-compat with
# any external caller that imports the constant. Live runs use build_system_prompt.
SYSTEM_PROMPT = build_system_prompt(None)


def _now() -> float:
    return time.time()


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read()


def _encode_image(url: str) -> 'dict | None':
    """Fetch + thumbnail + base64-encode for Anthropic vision input.

    Always thumbnails to keep the encoded payload comfortably under
    Anthropic's 5MB inline cap (base64 inflates ~1.33x). Pre-fix this only
    resized when raw bytes exceeded 5MB, which silently failed-open on
    most generated frames whose raw was 4-5MB (= ~5.3-6.6MB encoded).
    """
    try:
        raw = _download(url)
    except Exception as e:
        print(f"  fetch failed: {e}", file=sys.stderr)
        return None
    try:
        from PIL import Image  # type: ignore
        img = Image.open(io.BytesIO(raw))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        img.thumbnail((1080, 1920))  # preserve aspect
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        raw = buf.getvalue()
        # Belt + braces: re-encode harder if still too large (rare but
        # possible for ultra-detailed scenes that don't compress).
        if len(raw) > MAX_IMAGE_BYTES:
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=70)
            raw = buf.getvalue()
    except Exception as e:
        print(f"  thumbnail failed: {e} — falling back to raw bytes", file=sys.stderr)
        if len(raw) > MAX_IMAGE_BYTES:
            return None
    b64 = base64.standard_b64encode(raw).decode()
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/jpeg",
            "data": b64,
        },
    }


def _review_one(client, frame_url: str, seg_id: str, prompt_text: str,
                aspect: str, system_prompt: 'str | None' = None) -> 'tuple[dict | None, dict]':
    """Call Claude with vision. Returns (verdict_dict_or_None, usage_dict).

    system_prompt should be the series-specific text from build_system_prompt(
    series_id) — pre-fix this defaulted to the Finance-Bro-hardcoded constant
    which leaked into other series' reviews.
    """
    img = _encode_image(frame_url)
    if img is None:
        return None, {"fail_open": "fetch"}
    user_text = (
        f"Frame segment: {seg_id}\n"
        f"Project aspect: {aspect}\n\n"
        f"Prompt used to generate this frame:\n```\n{prompt_text}\n```\n\n"
        "Review the attached image against the checklist. Call report_frame_qa "
        "with your verdict."
    )
    try:
        resp = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=[
                {
                    "type": "text",
                    "text": system_prompt or SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=[REVIEW_TOOL],
            tool_choice={"type": "tool", "name": "report_frame_qa"},
            messages=[
                {
                    "role": "user",
                    "content": [img, {"type": "text", "text": user_text}],
                }
            ],
        )
    except Exception as e:
        return None, {"fail_open": f"api_error: {str(e)[:160]}"}

    verdict = None
    for block in resp.content:
        if getattr(block, "type", None) == "tool_use":
            verdict = block.input
            break
    usage = {
        "input": getattr(resp.usage, "input_tokens", 0),
        "output": getattr(resp.usage, "output_tokens", 0),
        "cache_write": getattr(resp.usage, "cache_creation_input_tokens", 0) or 0,
        "cache_read": getattr(resp.usage, "cache_read_input_tokens", 0) or 0,
    }
    return verdict, usage


def _cost(usage: dict) -> float:
    return (
        usage.get("input", 0) * PRICE_IN
        + usage.get("output", 0) * PRICE_OUT
        + usage.get("cache_write", 0) * PRICE_CACHE_WRITE
        + usage.get("cache_read", 0) * PRICE_CACHE_READ
    )


def _apply_deltas(prompt: str, deltas: list[str]) -> str:
    if not deltas:
        return prompt
    tail = "\n\n# VISION-REVIEW DELTAS (appended at regen):\n" + "\n".join(
        f"- {d}" for d in deltas
    )
    return prompt + tail


# Markers that flag a beat as object-only (no character on-frame). Grok's
# auto-routing has a strong tendency to inject humans even when the prompt
# explicitly bans them — Flux respects the ban better. When any of these
# markers appear in the prompt, force engine="flux" regardless of caller hint.
OBJECT_ONLY_MARKERS = (
    "no character",
    "no human figure",
    "no human anywhere",
    "no person",
    "no people",
    "no figure",
    "zero people",
    "zero humans",
    "no one in frame",
    "object-only",
    "still life",
)


def _is_object_only(prompt: str) -> bool:
    p = (prompt or "").lower()
    return any(m in p for m in OBJECT_ONLY_MARKERS)


def _regen(prompt: str, aspect: str, engine: str,
           protagonist_url: 'str | None') -> 'str | None':
    # Object-only beats: force Flux. Grok auto-routing on object-only beats
    # consistently injects unwanted characters (CD SHORT001 VO_002/003 shipped
    # with a stranger in supposedly-empty kitchen scenes — the failure that
    # promoted this rule).
    if _is_object_only(prompt) and engine != "flux":
        engine = "flux"
    refs = [protagonist_url] if (engine != "flux" and protagonist_url) else []
    try:
        sub = api.generate(prompt=prompt, aspect=aspect, reference_urls=refs,
                           engine=engine, mode="new")
    except api.ApiError as e:
        print(f"  regen submit failed: {e}", file=sys.stderr)
        return None
    status_url = sub.get("status_url")
    response_url = sub.get("response_url")
    if not status_url or not response_url:
        return None
    deadline = _now() + 180
    while _now() < deadline:
        time.sleep(3)
        try:
            st = api.generate_status(status_url, response_url)
            if st.get("done") and st.get("image_url"):
                return st["image_url"]
        except Exception:
            continue
    return None


def _phash_bytes(raw: bytes) -> int | None:
    """Perceptual hash of image bytes as a 64-bit int. None on failure."""
    if not _HAVE_PHASH:
        return None
    try:
        img = _PILImage.open(io.BytesIO(raw))
        h = imagehash.phash(img)  # 64-bit (8x8) by default
        return int(str(h), 16)
    except Exception:
        return None


def _phash_url(url: str) -> int | None:
    try:
        raw = _download(url)
    except Exception:
        return None
    return _phash_bytes(raw)


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _regen_for_adjacency(prompt: str, aspect: str, engine: str,
                         protagonist_url: str | None) -> str | None:
    """Same as _regen, but with the adjacency fix delta appended first."""
    patched = _apply_deltas(prompt, [ADJACENCY_FIX_DELTA])
    return _regen(patched, aspect, engine, protagonist_url)


def _check_adjacency(project_id: str, timeline: list[dict],
                     prompts_by_seg: dict[str, str],
                     results_by_seg: dict[str, dict],
                     aspect: str, protagonist_url: str | None,
                     threshold: int, dry_run: bool) -> list[dict]:
    """Post-per-frame pass: pHash every accepted frame, flag + auto-regen
    adjacent pairs whose Hamming distance is at or below threshold.

    Operates on the full timeline (not the filtered per-frame-review results)
    because the common failure mode is cluster-mapped segs — segments that
    share a frame_url with their neighbor because no distinct prompt was
    authored for the beat. Those segs would be skipped by the per-frame review
    (no prompt), yet they are exactly the adjacency violations we must catch.

    Fail-open: if imagehash isn't installed or pHash fails, return a single
    entry with skipped=True rather than blocking the pipeline.
    """
    if not _HAVE_PHASH:
        print("vision_qa: imagehash not installed — adjacency check skipped",
              file=sys.stderr)
        return [{"skipped": True, "reason": "no_imagehash"}]

    # Build the ordered list of (seg_id, frame_url) excluding video segments.
    # A segment with no frame_url contributes a None slot so adjacency across
    # it doesn't get compared.
    ordered: list[tuple[str, str | None]] = []
    for s in timeline:
        if s.get("is_video"):
            ordered.append((s.get("id"), None))
            continue
        ordered.append((s.get("id"), s.get("frame_url")))

    # Pick up any regen'd URLs the per-frame loop already patched.
    for i, (sid, url) in enumerate(ordered):
        r = results_by_seg.get(sid) or {}
        if r.get("final_url") and r["final_url"] != url:
            ordered[i] = (sid, r["final_url"])

    phashes: list[int | None] = [
        _phash_url(url) if url else None for (_, url) in ordered
    ]

    findings: list[dict] = []
    i = 0
    while i < len(ordered) - 1:
        sid_a, url_a = ordered[i]
        sid_b, url_b = ordered[i + 1]
        ph_a, ph_b = phashes[i], phashes[i + 1]
        if ph_a is None or ph_b is None:
            i += 1
            continue
        dist = _hamming(ph_a, ph_b)
        if dist > threshold:
            i += 1
            continue

        entry = {
            "pair": [sid_a, sid_b],
            "distance": dist,
            "threshold": threshold,
            "status": "flagged",
        }

        # Same-URL repetition (cluster-mapped segs) is the headline failure
        # mode — surface it distinctly so downstream sees it isn't just a
        # visually-similar regen but literally the same image bytes.
        if url_a and url_b and url_a == url_b:
            entry["same_url"] = True

        if dry_run:
            entry["status"] = "flagged_dry_run"
            findings.append(entry)
            i += 1
            continue

        # Auto-regen the later frame with the adjacency fix delta. If the
        # later seg has no prompt of its own (cluster-mapped), we can't regen
        # — surface that so the prompt-authoring stage fixes the root cause.
        orig_prompt = prompts_by_seg.get(sid_b, "")
        if not orig_prompt:
            entry["status"] = "no_prompt_for_regen"
            findings.append(entry)
            i += 1
            continue

        engine = "grok" if protagonist_url else "flux"
        new_url = _regen_for_adjacency(orig_prompt, aspect, engine,
                                       protagonist_url)
        if not new_url:
            entry["status"] = "regen_failed"
            findings.append(entry)
            i += 1
            continue

        try:
            api.patch_frame(project_id, sid_b, new_url, aspect=aspect)
            entry["patched"] = True
        except api.ApiError as e:
            entry["patched"] = False
            entry["patch_error"] = str(e)[:160]

        ordered[i + 1] = (sid_b, new_url)
        r_b = results_by_seg.get(sid_b)
        if r_b is not None:
            r_b["final_url"] = new_url
        new_ph = _phash_url(new_url)
        phashes[i + 1] = new_ph
        if new_ph is None:
            entry["status"] = "regen_rehash_failed"
        else:
            new_dist = _hamming(ph_a, new_ph)
            entry["post_regen_distance"] = new_dist
            entry["new_url"] = new_url
            entry["status"] = (
                "regen_passed" if new_dist > threshold
                else "regen_still_too_similar"
            )

        findings.append(entry)
        i += 1

    return findings


def _append_improvement(entry: dict) -> None:
    d = Path(__file__).parent.parent / "state" / "_global"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "improvement.jsonl").open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


def run(project_id: str, only_seg: str | None = None, max_iters: int = 3,
        max_usd: float = 0.50, dry_run: bool = False,
        check_adjacency: bool = True,
        adjacency_threshold: int = ADJACENCY_THRESHOLD) -> dict:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not _HAVE_SDK or not api_key:
        print("vision_qa: SDK or ANTHROPIC_API_KEY missing — fail-open, skipping",
              file=sys.stderr)
        return {"ok": True, "skipped": True, "reason": "no_sdk_or_key"}
    client = anthropic.Anthropic(api_key=api_key)

    bundle = api.bundle(project_id)
    meta = bundle.get("meta") or {}
    aspect = meta.get("aspect") or "9:16"
    series_id = meta.get("series_id")
    series_system_prompt = build_system_prompt(series_id)
    tl = bundle.get("timeline") or []
    prompts = bundle.get("prompts") or {}
    protagonist = (bundle.get("protagonist") or {}).get("url")

    results = []
    total_cost = 0.0
    budget_exceeded = False

    for seg in tl:
        sid = seg.get("id")
        if only_seg and sid != only_seg:
            continue
        frame_url = seg.get("frame_url")
        prompt_text = (prompts.get(sid) or {}).get("prompt", "")
        if not frame_url or not prompt_text:
            results.append({"seg": sid, "skipped": True, "reason": "no_frame_or_prompt"})
            continue
        if seg.get("is_video"):
            results.append({"seg": sid, "skipped": True, "reason": "is_video"})
            continue

        outcome = {"seg": sid, "iterations": [], "final_url": frame_url}
        engine = "grok" if protagonist else "flux"
        current_url = frame_url
        current_prompt = prompt_text

        for attempt in range(1, max_iters + 1):
            if budget_exceeded:
                outcome["halted"] = "budget"
                break
            print(f"[{sid}] iter {attempt} — reviewing", flush=True)
            verdict, usage = _review_one(client, current_url, sid,
                                         current_prompt, aspect,
                                         system_prompt=series_system_prompt)
            cost = _cost(usage)
            total_cost += cost
            outcome["iterations"].append({
                "n": attempt, "url": current_url,
                "verdict": verdict, "usage": usage, "cost_usd": round(cost, 5),
            })
            if total_cost > max_usd:
                budget_exceeded = True
                print(f"  budget cap $$ {max_usd:.2f} exceeded — fail-open",
                      file=sys.stderr)
                break
            if verdict is None:
                # fail-open — accept current, move on
                outcome["halted"] = "review_failed_fail_open"
                break
            if verdict.get("overall_pass"):
                outcome["halted"] = "pass"
                break
            if dry_run or attempt == max_iters:
                outcome["halted"] = "dry_run" if dry_run else "max_iters"
                break
            # Prepare next iteration
            deltas = verdict.get("fix_deltas") or []
            current_prompt = _apply_deltas(current_prompt, deltas)
            hint = verdict.get("recommend_engine", "keep")
            if hint == "switch_to_flux":
                engine = "flux"
            elif hint == "switch_to_grok":
                engine = "grok"
            new_url = _regen(current_prompt, aspect, engine, protagonist)
            if not new_url:
                outcome["halted"] = "regen_failed"
                break
            current_url = new_url

        outcome["final_url"] = current_url
        if not dry_run and current_url != frame_url:
            try:
                api.patch_frame(project_id, sid, current_url, aspect=aspect)
                outcome["patched"] = True
            except api.ApiError as e:
                outcome["patched"] = False
                outcome["patch_error"] = str(e)[:160]
        _append_improvement({
            "ts": _now(), "project_id": project_id, "seg_id": sid,
            "iterations": len(outcome["iterations"]),
            "halted": outcome.get("halted"),
            "final_url": current_url, "cost_usd": round(
                sum(it["cost_usd"] for it in outcome["iterations"]), 5),
        })
        results.append(outcome)

    adjacency_findings: list[dict] = []
    if check_adjacency and not only_seg:
        # Only run adjacency when reviewing the whole timeline. If caller
        # restricted to a single seg, adjacency doesn't make sense.
        prompts_by_seg = {
            sid: (prompts.get(sid) or {}).get("prompt", "") for sid in prompts
        }
        results_by_seg = {r.get("seg"): r for r in results if r.get("seg")}
        adjacency_findings = _check_adjacency(
            project_id=project_id,
            timeline=tl,
            prompts_by_seg=prompts_by_seg,
            results_by_seg=results_by_seg,
            aspect=aspect,
            protagonist_url=protagonist,
            threshold=adjacency_threshold,
            dry_run=dry_run,
        )
        # Log adjacency outcomes to the improvement log for parity with per-
        # frame iterations.
        for f in adjacency_findings:
            if f.get("skipped"):
                continue
            _append_improvement({
                "ts": _now(), "project_id": project_id,
                "adjacency_pair": f.get("pair"),
                "distance": f.get("distance"),
                "status": f.get("status"),
                "post_regen_distance": f.get("post_regen_distance"),
            })

    # Shipping verdict: fail on any unresolved adjacency violation OR any
    # frame whose FINAL verdict left a HARD gate failing. Pre-fix, vision_qa
    # exited 0 even when hard gates were detected-but-unfixed (budget cap or
    # max_iters). That let CD SHORT001 ship with `no_outer_matte` failures
    # the reviewer had explicitly flagged. Hard gates are non-negotiable —
    # if the regen loop couldn't fix them, block the render.
    # Phase 5a (2026-04-25) — promote `style_on_model` to hard gate for
    # series with a locked visual register. Photoreal output on a CD/CEO/CU/
    # Finance Bro/Dr Reid frame is a series-identity break, not a polish
    # issue. Generic series stay permissive.
    REGISTER_LOCKED = {
        "constant_domination", "ceoanimated", "constantly_unemployed",
        "financebro", "drstickmanreid",
    }
    series_norm = (project_series_id or "").lower().replace(" ", "_") if 'project_series_id' in dir() else ""
    try:
        proj_meta = (api.bundle(project_id).get("meta") or {})
        series_norm = (proj_meta.get("series_id") or "").lower().replace(" ", "_")
    except Exception:
        pass
    if series_norm in REGISTER_LOCKED:
        HARD_GATES = ("aspect_match", "no_outer_matte", "no_face_dots", "style_on_model")
    else:
        HARD_GATES = ("aspect_match", "no_outer_matte", "no_face_dots")
    hard_gate_failures: list[dict] = []
    for r in results:
        iters = r.get("iterations") or []
        if not iters:
            continue
        last_verdict = iters[-1].get("verdict") or {}
        checks = last_verdict.get("checks") or {}
        for gate in HARD_GATES:
            ck = checks.get(gate) or {}
            if ck.get("pass") is False:
                hard_gate_failures.append({
                    "seg": r.get("seg"),
                    "gate": gate,
                    "note": ck.get("note", "")[:200],
                    "halted": r.get("halted"),
                })
                break  # one failure per seg is enough to block

    any_unresolved = any(
        (f.get("status") in {"regen_still_too_similar", "regen_failed",
                             "regen_rehash_failed", "no_prompt_for_regen",
                             "flagged_dry_run"})
        for f in adjacency_findings
    )

    return {
        "ok": (not any_unresolved) and (not hard_gate_failures),
        "hard_gate_failures": hard_gate_failures,
        "project_id": project_id,
        "aspect": aspect,
        "total_cost_usd": round(total_cost, 5),
        "budget_usd": max_usd,
        "budget_exceeded": budget_exceeded,
        "results": results,
        "adjacency": {
            "enabled": check_adjacency and not only_seg,
            "threshold": adjacency_threshold,
            "findings": adjacency_findings,
            "unresolved": any_unresolved,
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--project", required=True)
    p.add_argument("--seg", default=None)
    p.add_argument("--max-iters", type=int, default=3)
    p.add_argument("--max-usd", type=float, default=None,
                   help="cost cap. Default: scaled to segment count "
                        "(~$0.06/seg, min $1.00). Was $0.50 fixed pre-fix, "
                        "which let CD SHORT001 run out of budget mid-loop.")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-adjacency", action="store_true",
                   help="skip the post-review pHash adjacency repetition check")
    p.add_argument("--adjacency-threshold", type=int, default=ADJACENCY_THRESHOLD,
                   help=f"max Hamming distance (0-64) on pHash to flag as "
                        f"repetition; default {ADJACENCY_THRESHOLD}")
    args = p.parse_args()

    # Scale budget to segment count if not explicitly set. ~$0.06/seg covers
    # 2-iter regen for object-only beats with prompt caching; min $1.00 so
    # tiny shorts still get a reasonable floor.
    max_usd = args.max_usd
    if max_usd is None:
        try:
            tl_len = len(api.bundle(args.project).get("timeline") or [])
        except Exception:
            tl_len = 17  # default-short fallback
        max_usd = max(1.00, round(0.06 * tl_len, 2))
        print(f"vision_qa: scaled --max-usd to ${max_usd:.2f} for {tl_len} segs",
              file=sys.stderr)

    out = run(args.project, only_seg=args.seg, max_iters=args.max_iters,
              max_usd=max_usd, dry_run=args.dry_run,
              check_adjacency=not args.skip_adjacency,
              adjacency_threshold=args.adjacency_threshold)
    print(json.dumps(out, indent=2, default=str))
    # Exit non-zero when adjacency leaves unresolved repetition OR any
    # frame's final verdict has a HARD gate failing.
    sys.exit(0 if out.get("ok") else 1)


if __name__ == "__main__":
    main()
