# Backend Setup

The orchestrator talks to a contact-sheet backend through `WM_BASE`, `WM_USER`, and `WM_PASS`.

## Required Capabilities

At minimum, the backend must support:

- project CRUD
- script storage
- voice selection and TTS
- transcription and word timings
- timeline alignment
- prompt storage
- image generation job submission and polling
- frame storage
- render generation

The expected route contract is documented in `producer-skill/reference/api.md`.

## Deployment Shape

The original system used:

- Next.js on Vercel
- Supabase Storage bucket named `wm-contact-sheet`
- Basic auth in front of all API routes
- provider integrations for ElevenLabs, OpenAI/Whisper, FAL, Gemini, and YouTube

Curtis can keep that stack or implement the same API contract against his own infrastructure.
