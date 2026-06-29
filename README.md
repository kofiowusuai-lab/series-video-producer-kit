# Series Video Producer Kit

Reusable handoff package for adapting the series video production system to a new show.

This repo is organized around a reusable engine:

- `producer-skill/` — agent-facing workflow instructions and prompt references
- `orchestrator/` — Python scripts that drive the backend project lifecycle
- `series-template/` — copy this folder to define a new series
- `backend/` — integration notes for the WM contact-sheet backend
- `docs/` — setup, operations, and adaptation guides

## Current Status

The producer skill and orchestrator scripts are included. The WM contact-sheet backend has now been recovered and published separately:

- Public harness shell: https://wm-contact-sheet.vercel.app/
- Source repo: https://github.com/kofiowusuai-lab/wm-contact-sheet

Use this kit as the production/orchestration layer and use `wm-contact-sheet` as the local visual contact-sheet harness. Public users should run their own local copy of `wm-contact-sheet` with their own provider keys; they should not use the maintainer's hosted backend or generations.

## Quick Start

1. Copy `.env.example` to `.env` and fill in provider keys.
2. Clone the WM contact-sheet harness if you need the local UI:

```bash
git clone https://github.com/kofiowusuai-lab/wm-contact-sheet.git
cd wm-contact-sheet
npm run harness
```

3. Connect the orchestrator to the backend described in `backend/README.md`.
4. Copy `series-template/` to a new series folder and fill in the series bible, voice, characters, and prompt framework.
5. Install Python and Node dependencies for the backend/orchestrator environment.
6. Run a dry provision against the backend:

```bash
python orchestrator/api.py provision \
  --series-id sample_series \
  --episode-num 1 \
  --title "Pilot Episode" \
  --aspect 9:16 \
  --voice-id your_voice_id
```

## What Curtis Should Customize

- Series voice and editorial rules in `series-template/CLAUDE.md`
- Script structure in `series-template/Series Description/script-framework.md`
- Visual style in `series-template/Series Description/prompt-framework.md`
- Character and location references
- Voice provider and default voice ids
- QA strictness and retry budgets
- Publishing flow: local export, approval-only, YouTube upload, or platform drafts

## Safety

Do not commit real `.env` files, generated media, runtime state, or provider credentials.

## Agent Quick Start

When another user gives this repo link to an agent, the expected flow is:

```bash
git clone https://github.com/kofiowusuai-lab/series-video-producer-kit.git
cd series-video-producer-kit
cp .env.example .env
python orchestrator/run.py --help
```

Then clone and start the contact-sheet harness when visual review is needed:

```bash
git clone https://github.com/kofiowusuai-lab/wm-contact-sheet.git ../wm-contact-sheet
cd ../wm-contact-sheet
npm run harness
```

Agent operating rules are in `AGENTS.md`. The important rule is that every user owns their own provider keys, backend state, contact-sheet project data, generated frames, and rendered videos.
