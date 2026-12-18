# Third-party notices

This inventory records direct dependencies and bundled assets observed on 2026-07-13. Exact resolved versions and hashes are authoritative in `backend/requirements*.lock` and `frontend/package-lock.json`. Each dependency retains its own copyright and license; this summary is not a substitute for its full license text.

## Backend direct dependencies

| Component | Declared license |
|---|---|
| FastAPI, Pydantic, pydantic-settings, SQLAlchemy, Alembic, Anthropic SDK, openpyxl | MIT |
| Uvicorn, HTTPX, sse-starlette, python-dotenv, psutil | BSD-3-Clause |
| asyncpg, pytesseract | Apache-2.0 |
| Pillow | MIT-CMU |
| ReportLab | BSD license (see upstream license text) |
| cryptography | Apache-2.0 OR BSD-3-Clause |
| Playwright (optional browser automation) | Apache-2.0 |
| edge-tts (neural voices) | LGPL-3.0 |

`edge-tts` sends the spoken text to Microsoft's online voice service; no voice models are bundled.

## Frontend direct dependencies

React, React DOM, TanStack React Query, Framer Motion, React Markdown, React Router, Vite, Vitest, Tailwind CSS, PostCSS, Autoprefixer, jsdom and Testing Library declare MIT licenses. `lucide-react` declares ISC. TypeScript declares Apache-2.0. See `frontend/package-lock.json` for resolved versions and transitive packages.

## Fonts

The UI currently loads JetBrains Mono and Orbitron from Google Fonts at runtime. Both upstream projects publish the font software under SIL Open Font License 1.1:

- JetBrains Mono: https://github.com/JetBrains/JetBrainsMono
- Orbitron: https://github.com/googlefonts/orbitron-vf

If fonts are self-hosted, include the corresponding OFL text with the distributed files and observe reserved-font-name conditions, if any.

## Legacy Piper models

The Piper TTS engine was removed. The ONNX files still tracked under `storage/piper/` are unused and can be deleted with `git rm -r storage/piper`.

## Optional faster-whisper speech recognition

`faster-whisper` is an optional local STT engine distributed under the MIT
License. It and its native/runtime dependencies are isolated in
`requirements-stt.lock` and are installed only with `INSTALL_LOCAL_STT=true`.
Whisper model files are downloaded separately at runtime; preserve the exact
model card and license for the selected checkpoint when redistributing a model.

## External tools and services

VS Code, WSL, Cloud Code, Codex CLI, Claude CLI, OpenAI, OpenRouter, NVIDIA and Anthropic are integrated or invoked as separate products/services and are not included under the project license. Their names are used only to describe interoperability; their own terms apply.
