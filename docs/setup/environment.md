# Environment Setup

Copy `.env.example` to `.env` and fill only the providers you intend to use.

Required for the default orchestrator:

```bash
export WM_BASE="https://your-contact-sheet-app.example.com"
export WM_USER="review"
export WM_PASS="..."
export SUPABASE_URL="https://your-project.supabase.co"
export SUPABASE_BUCKET="wm-contact-sheet"
```

Required by common stages:

- `ELEVENLABS_API_KEY` for TTS
- `OPENAI_API_KEY` for transcription if the backend uses OpenAI Whisper
- `FAL_API_KEY` for reference upload and frame/video generation
- `ANTHROPIC_API_KEY` for optional vision QA and metadata
- `GEMINI_API_KEY` for optional prompt/autofill/subject checks

Optional:

- `RENDER_TELEGRAM_BOT_TOKEN` and `RENDER_TELEGRAM_CHAT_ID` for approval review
- YouTube OAuth values for upload
- `ZERNIO_API_KEY` for platform draft creation
