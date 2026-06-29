# API Reference — Contact-Sheet Backend

Keyed by stage. Every endpoint requires HTTP Basic auth or an equivalent private auth layer.

Base URL comes from `WM_BASE`. Supabase storage URL comes from `SUPABASE_URL` and `SUPABASE_BUCKET`.

## Listing / reading

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/projects` | `{projects: [ProjectMeta]}` |
| GET | `/api/projects/{id}` | Full bundle: meta, script, timeline, prompts, approvals, characters, cast, voiceover_url, voiceover_generations |
| GET | `/api/projects/{id}/words` | `{words, full_text, segments, total_words, total_duration}` |
| GET | `/api/projects/{id}/prompts` | `{prompts: {seg_id: {prompt, narration, wardrobe}}}` |
| GET | `/api/projects/{id}/frames` | `{frames: {seg_id: {url, aspect, ...}}}` |
| GET | `/api/series` | List all series |
| GET | `/api/series/{id}` | One series + episodes |
| GET | `/api/voices` | Personal ElevenLabs voices |
| GET | `/api/voices/library?q=…` | Keyword search of 11k-voice library |
| POST | `/api/voices/library/search` | Smart search via Gemini (body: `{query, limit}`) |

## Provisioning

| Method | Path | Body | Purpose |
|---|---|---|---|
| POST | `/api/series` | `{id, title, framework?}` | Create series if not exists |
| POST | `/api/series/{id}/episodes` | `{episode_number, title, aspect}` | New project within series |
| PATCH | `/api/projects/{id}` | `{aspect?, archived?, upload_meta?}` | Update meta |
| PUT | `/api/projects/{id}/voice` | `{voice_id, voice_name}` | Set project voice |
| PUT | `/api/projects/{id}/script` | `{script}` | Upload narration text (plain or `@NAME:`-tagged) |

## Audio

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/projects/{id}/tts` | Kick off ElevenLabs TTS for the current voice + script. Slow (can exceed Vercel 30s; poll meta.voiceover_url). |
| POST | `/api/projects/{id}/upload-voiceover/signed-url` | Get a Supabase signed PUT URL for large audio uploads (bypass Vercel 4.5MB body cap) |
| POST | `/api/projects/{id}/upload-voiceover` | Two shapes: `{uploaded: true, mime, bytes}` (after signed PUT) OR `{data_url}` (small files only). |
| POST | `/api/projects/{id}/voiceovers/select` | Swap to a previously-generated voiceover version |

## Transcription + timeline

| Method | Path | Body | Purpose |
|---|---|---|---|
| POST | `/api/projects/{id}/transcribe` | `{}` or `{audio_url}` | Whisper-1 with word+segment granularities. Writes words.json. |
| POST | `/api/projects/{id}/align` | `{}` | First-pass sentence-level timeline from words.json |
| POST | `/api/projects/{id}/resegment` | `{pause_thresh?}` | Dense word-pause chunking. Default 0.35; use 0.15 for shorts density, 0.10 if needed. Resets prompts.json. |
| POST | `/api/projects/{id}/realign-preserve` | — | Re-align after script edit, preserve segment ids/prompts where possible |
| POST | `/api/projects/{id}/timeline/split` | `{seg_id, at_seconds}` | Split a segment |
| POST | `/api/projects/{id}/timeline/merge` | `{seg_ids}` | Merge adjacent segments |
| POST | `/api/projects/{id}/snap-timeline` | — | Snap segment boundaries to word boundaries |

## Prompts

| Method | Path | Body | Purpose |
|---|---|---|---|
| PUT | `/api/projects/{id}/prompts` | `{seg_id, prompt, narration?, wardrobe?}` | Upsert one |
| POST | `/api/projects/{id}/prompts` | `{bulk: true, prompts: {seg_id: {prompt, narration, wardrobe}}, replace?: bool}` | Bulk merge (default) or replace |
| POST | `/api/projects/{id}/scrub-prompts` | — | Gemini cleans/normalises existing prompts |
| POST | `/api/projects/{id}/parse-prompts` | `{markdown}` | Parse a `prompts.md` file into the map |
| POST | `/api/ai/autofill-prompts` | `{project_id}` | Auto-generate prompts from narration via Gemini |
| POST | `/api/ai/rewrite-narration` | `{transcript, approx_word_count, style_hint?}` | Gemini rewrite for in-my-voice flow |

## Frames

| Method | Path | Body | Purpose |
|---|---|---|---|
| POST | `/api/generate` | `{prompt, aspect, image_urls?, mode?: "new"\|"edit"}` | Submit FAL job; returns `{request_id, status_url, response_url}`. Poll response_url. |
| POST | `/api/projects/{id}/frames` | `{updates: [{seg_id, frame_url, aspect?}]}` | Batch replace |
| POST | `/api/projects/{id}/frames/batch-patch` | `{updates: […]}` | Batch merge |
| PATCH | `/api/projects/{id}/frames/{seg}` | `{frame_url?, aspect?, ken_burns?}` | Single |
| POST | `/api/qa/white-border` | `{frame_url}` | Detects + optionally crops white/cream matte. Returns `{has_border, border_area_pct, auto_fixable, fixed_url}`. |

## Render / upload

| Method | Path | Body | Purpose |
|---|---|---|---|
| POST | `/api/generate-video` | `{project_id, profile?}` | Final render (ken_burns + captions) |
| POST | `/api/projects/{id}/upload-youtube` | `{title, description, tags, kind, thumbnail_seg_id?, thumbnail_url?}` | Upload to the series' default channel (see `/api/series/{id}/youtube-channel`) |

## Reference assets

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/projects/{id}/locations` | Project's location plates (merged from library) |
| POST | `/api/projects/{id}/locations` | Add one (or auto-describe via Gemini) |
| DELETE | `/api/projects/{id}/locations?id=…` | Remove project-local fork |
| GET | `/api/locations/library/{id}` | Shared library for a series |
| PATCH | `/api/locations/library/{id}` | Owner-only edit (e.g. wipe all plates) |
| POST | `/api/projects/{id}/locations/subscribe` | Subscribe project to a library |
| POST | `/api/projects/{id}/locations/fork` | Fork a library plate into project-local |
| POST | `/api/upload-protagonist` | Upload character identity PNG |
| GET | `/api/projects/{id}/refs/{kind}` | Get refs of a kind |

## Failure modes the orchestrator must handle

- **413 on upload-voiceover** — always use signed-url path for files >3MB (Vercel function body cap ~4.5MB)
- **"empty transcript"** on stage 6 — audio is silent, likely TTS quota/config issue. Retry TTS with a different voice first; if still empty, fall back to user-uploaded audio.
- **Resegment count < target** — lower pause_thresh progressively (0.15 → 0.10 → 0.08). If still too low, the script has no punctuation hooks — transplant from script.md.
- **Frame generates return 1:1 or 16:9 on a 9:16 project** — fixed via STYLE_ANCHOR + ASPECT_DIRECTIVE rewrite in `app/api/generate/route.ts`. If frames still come back wrong, ensure you're on the latest Vercel deploy.
- **Render fails on border check** — autoFixBorders runs automatically; if it still flags, manually regen the offending segment via qa.py.
