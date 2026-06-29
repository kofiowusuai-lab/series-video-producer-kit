---
name: series-video-producer
description: End-to-end AI video series producer. Use when producing a repeatable short-form or long-form series from a series bible: topic selection, script, TTS, transcription, beat alignment, prompt generation, image/video frame generation, QA, regeneration, render, approval, metadata, and publishing/draft handoff.
---

# Series Video Producer

Use this skill when the user wants to produce an episode for a repeatable video series, not a one-off edit.

## Required Inputs

Before production, confirm:
- Series id and display name
- Episode number or "next"
- Format: short, long-form, or both
- Target aspect: `9:16`, `16:9`, or `1:1`
- Series folder path
- Voice provider and voice id
- Publishing destination or draft destination
- Whether human approval is required before publishing

## Series Folder Contract

Each series should live in a folder with this shape:

```text
<Series>/
├── CLAUDE.md
├── state.md
├── Series Description/
│   ├── series-bible.md
│   ├── script-framework.md
│   ├── prompt-framework.md
│   └── distribution.md
├── Characters/
│   ├── 9x16/
│   └── 16x9/
├── Locations/
├── Voices/
│   └── voices.md
└── Episodes/
```

Read `CLAUDE.md`, `state.md`, and `Series Description/*` before making creative decisions.

## Production Stages

1. **Intake:** choose the next episode, validate it is not already shipped, and load the series rules.
2. **Research:** gather sources for any factual claims. Never cite a stat without a source.
3. **Script:** write the narration in the series voice and fit the requested duration.
4. **Provision:** create or load the backend project with series id, episode number, aspect, and voice.
5. **Audio:** generate or upload voiceover.
6. **Transcribe:** produce word and segment timing.
7. **Align:** create timeline segments. One complete sentence should map to one visual beat unless the series explicitly uses micro-cuts.
8. **Prompt:** generate per-beat prompts using the series prompt framework and reference assets.
9. **Generate frames:** create stills or clips for each beat, with references wired per segment.
10. **QA:** check aspect, full bleed, visual relevance, text leaks, character consistency, and style drift.
11. **Regenerate:** fix only failing beats when possible. Cap retries and escalate persistent failures.
12. **Render:** compose final MP4 with captions/subtitles/music according to the series spec.
13. **Approval:** send a numbered review cut if the workflow requires human approval.
14. **Metadata:** produce title, description, hashtags, alt text, and platform-specific fields.
15. **Publish or draft:** publish only when approved; otherwise create platform drafts.

## Infrastructure

The default implementation uses:
- Contact-sheet backend API for project state, timelines, prompts, frames, rendering, and uploads
- Supabase Storage for project media
- Python orchestrator scripts in `orchestrator/`
- Optional Telegram approval gate
- Optional YouTube/Zernio publishing or draft handoff

Set all service details through environment variables. Do not hardcode live credentials in skill files or scripts.

## QA Rules

Always verify before render:
- Correct aspect and full-bleed framing
- No white/black/gray borders or matte
- No generated captions, signs, labels, or readable accidental text unless explicitly requested
- Main subject is grounded and not cropped badly
- Recurring characters match their canonical references
- Adjacent frames vary by visual category, not only pose
- Story relevance to the narration beat

If QA fails, repair the smallest unit that can fix the issue. If repeated failures hit the retry cap, stop and report the failing beat, cause, and next concrete option.

## References

- `reference/api.md` — backend endpoint contract
- `reference/qa-rules.md` — QA and regeneration heuristics
- `reference/prompt-patterns.md` — prompt structure and style locks
- `reference/harness.md` — queue/cron/agent-loop operation
- `prompts/script-shorts.md` — short script drafting prompt
- `prompts/frame-7block.md` — per-frame prompt drafting prompt
