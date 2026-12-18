# Briefing Voice Output Spec

**Status:** Implemented  
**Created:** 2026-06-11  
**Agent roles:** backend-agent, devops-agent  

---

## Objective

Generate spoken audio of the morning briefing using edge-tts neural voices, so the user can hear the briefing hands-free at no TTS cost.

## User Story

As Usuário, I want the morning briefing to be spoken aloud via neural TTS, so that I can listen while doing other things.

## Acceptance Criteria

- [ ] AC1: `POST /api/tts/synthesize` accepts text and returns audio stream
- [ ] AC2: Audio uses a pt-BR neural edge-tts voice (MP3)
- [ ] AC3: Endpoint returns 503 if edge-tts is unavailable (network/timeout)
- [ ] AC4: Briefing page has "Listen" button that triggers TTS playback
- [ ] AC5: Voice configurable via `AURORA_TTS_VOICE` (neural voices only)

## Out of Scope

- NOT: Other cloud TTS (ElevenLabs, Azure, Google)
- NOT: Multiple voice selection in UI
- NOT: TTS for non-briefing content (tasks, automations)

## Technical Notes

- Voice: `AURORA_TTS_VOICE` env var
- Service in `backend/app/services/tts_edge.py` (exists)
- Router in `backend/app/routers/tts.py` (exists)

## Affected Systems

| System | Impact |
|--------|--------|
| `backend/app/routers/tts.py` | TTS endpoint |
| `backend/app/services/tts_edge.py` | edge-tts integration |
| `frontend/src/` | Listen button in briefing page |
| `.env.example` | `AURORA_TTS_*` vars |

## Dependencies

- Blocked by: Briefing generation working
- Related ADR: `docs/adr/0006-tts-piper.md` (superseded; see `.ai/decisions.md`)

## Validation

```bash
curl -X POST http://localhost:8091/api/tts/synthesize \
  -H "Content-Type: application/json" \
  -d '{"text":"Hello world"}' --output test.mp3
```
