# AGENTS.md

## Purpose

This repo is the reusable production/orchestration kit for series video workflows. Agents use it to define a show, generate episode prompts/scripts, send work into a contact-sheet backend, run QA, and prepare handoff artifacts.

## Related Harness

The WM contact-sheet UI/backend is published separately:

- Live public shell: `https://wm-contact-sheet.vercel.app/`
- Source: `https://github.com/kofiowusuai-lab/wm-contact-sheet`

For real work, clone `wm-contact-sheet` and run `npm run harness` locally with the user's own provider keys.

## Start

```bash
cp .env.example .env
python orchestrator/api.py --help
python orchestrator/run.py --help
```

## Agent Rules

- Use `series-template/` as the starting point for a new show.
- Keep generated media, runtime state, approvals, and `.env*` out of git.
- Never commit provider keys, contact-sheet Basic Auth credentials, Supabase service roles, or generated project data.
- Treat the hosted contact-sheet URL as a public shell only; do not assume public API access.
- Run orchestration steps in dry-run/provision mode before producing final media.
- Document any live deployment URLs in the downstream repo README.

## Required User Inputs

- Series bible or show premise.
- Episode title/number.
- Voice IDs and provider keys.
- Contact-sheet backend URL or local harness URL.
- Approval policy for generation, QA, render, and publishing.
