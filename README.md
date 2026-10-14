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

1. Copy `.env.example` to `.env`, configure your backend, and export the values into the process environment (see below).
2. Clone the WM contact-sheet harness if you need the local UI:

```bash
git clone https://github.com/kofiowusuai-lab/wm-contact-sheet.git
cd wm-contact-sheet
npm run harness
```

3. Connect the orchestrator to the backend described in `backend/README.md`.
4. Copy `series-template/` to a new series folder and fill in the series bible, voice, characters, and prompt framework.
5. Use Python 3.10+ for the scripts; install optional stage dependencies and the separate backend's documented Node dependencies.
6. Once you authorize creating a project on your own backend, run provision. This command sends real POST/PATCH requests; it is not a dry-run:

```bash
python orchestrator/api.py provision \
  --series-id sample_series \
  --series-title "Sample Series" \
  --episode-num 1 \
  --title "Pilot Episode" \
  --aspect 9:16 \
  --voice-id your_voice_id
```

## What to Customize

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

## Runtime configuration and dependencies

The Python API module validates `WM_BASE`, `WM_USER`, `WM_PASS`, and
`SUPABASE_URL` at import time, including when requesting `--help`. It reads the
process environment and does not parse `.env`. Export configured values before
launching scripts. In a POSIX shell, a trusted, shell-compatible local file can be
loaded with:

```bash
set -a
. ./.env
set +a
python3 orchestrator/api.py --help
python3 orchestrator/run.py --help
```

Sourcing a file executes shell text; use only your own reviewed local configuration.
`SUPABASE_BUCKET` defaults to `wm-contact-sheet`. See
[environment setup](docs/setup/environment.md), [backend setup](docs/setup/backend.md),
and [the backend integration notes](backend/README.md).

The example declares these configuration names; configure only the integrations
you use, and put backend secrets in the backend's environment:

| Area | Variable names |
| --- | --- |
| Backend API | `WM_BASE`, `WM_USER`, `WM_PASS` |
| Storage/server integration | `SUPABASE_URL`, `SUPABASE_BUCKET`, `SUPABASE_SERVICE_ROLE_KEY`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY` |
| Providers | `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `FAL_API_KEY`, `GEMINI_API_KEY`, `ELEVENLABS_API_KEY` |
| Approval delivery | `RENDER_TELEGRAM_BOT_TOKEN`, `RENDER_TELEGRAM_CHAT_ID` |
| Optional publishing | `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `ZERNIO_API_KEY` |

Core API/run scripts use Python's standard library. Image QA/border tooling uses
Pillow; vision QA optionally imports `anthropic` and `imagehash`. For those stages,
use an isolated environment and install only needed packages:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install Pillow anthropic ImageHash
```

No requirements lockfile or Python package installer is included. FFmpeg/ffprobe
are needed by render/approval helpers. The separate contact-sheet backend has its
own setup and API contract; a public shell URL is not evidence of authenticated
API access or available generation providers.

## Stage-by-stage workflow

Use [the producer skill](producer-skill/SKILL.md),
[API route reference](producer-skill/reference/api.md), and
[production flow](docs/operations/production-flow.md) for the full contract.
The `orchestrator/` scripts are the command examples' implementation lane;
`producer-skill/scripts/` contains another copy for packaging the agent skill.
Keep changes to the two copies coordinated in downstream adaptations.

`run.py` defines intake, script, provision, upload-script, TTS, transcription,
alignment, prompts, frames, QA, render-upload, and await-approval stages. Intake,
script drafting, and missing prompt input return instructions for an agent rather
than autonomously writing a finished episode. Prepared script and prompt files
are required to proceed through those handoffs.

After creating a project, deterministic stages can be invoked separately:

```bash
python3 orchestrator/api.py upload-script --project PROJECT_ID --script-file ./script.md
python3 orchestrator/run.py --project PROJECT_ID --stage tts
python3 orchestrator/run.py --project PROJECT_ID --stage transcribe
python3 orchestrator/run.py --project PROJECT_ID --stage align
python3 orchestrator/run.py --project PROJECT_ID --stage prompts --prompts-json ./prompts.json
python3 orchestrator/run.py --project PROJECT_ID --stage qa --no-regen
```

These are live backend operations. TTS, transcription, frame generation, and
vision review may incur provider charges. `--no-regen` prevents QA regeneration;
it is not a general offline mode. `--upload` opts the render-upload stage into
YouTube publishing; `--auto-approve` changes orchestration gating and is not user
permission to publish or send messages. Retain your own approval policy.

## Outputs and portability limits

Checkpoint data is written beneath `state/PROJECT_ID/`, including `state.json`
and stage-specific sidecars; generated frames, audio, and backend project state
are held by the configured backend/storage. Render helpers produce MP4 artifacts;
metadata/approval helpers prepare platform copy and review handoffs. Do not commit
runtime state, media, credentials, or approval delivery details.

This is an adaptation kit, not a standalone turnkey renderer. `run.py` and
metadata helpers refer to a historical series workspace beneath
`~/.openclaw/$1,000,000 Pipeline`. Some aliases and subtitle defaults are tied to
existing shows. `orchestrator/render.py` invokes an external
`~/.openclaw/video-pipeline/scripts/render_from_supabase.py` that is not included.
Review and adapt those paths/show assumptions, or use a compatible backend render
endpoint, before attempting a new local production. Simply copying
`series-template/` to an arbitrary directory does not change these script paths.

## Verification and troubleshooting

No automated test suite is included. Offline syntax validation without generating
media, importing API configuration, or writing bytecode:

```bash
python3 - <<'PYCODE'
import ast
from pathlib import Path
for root in (Path('orchestrator'), Path('producer-skill/scripts')):
    for script in root.glob('*.py'):
        ast.parse(script.read_text(), filename=str(script))
print('Python syntax checked')
PYCODE
```

For configured integration checks, inspect `api.py --help` and use `api.py list`
only against your own backend. HTTP 401/403 suggests auth/access mismatch; 404
suggests a route-contract mismatch. The API helper retries network/server errors
up to three attempts and fails fast on other HTTP errors. Missing environment
errors can occur before help parsing. Missing upstream-renderer errors require
installing/adapting that separate renderer, not adding provider keys repeatedly.
Inspect checkpoint status before resuming; remote side effects are not undone by
local failure or rerunning a stage.

There is no repository-level license file in this checkout; review usage rights
before redistributing the kit or third-party assets.
