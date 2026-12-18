"""Configuração central (pydantic-settings). Lê do ambiente / .env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Raiz do projeto = pasta-mãe de backend/ (este arquivo está em backend/app/).
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_LLM_PROVIDER = "openrouter"

# Modelos atuais da Anthropic por papel da Aurora. "fast" é o papel barato
# usado em testes, roteamento e na degradação por orçamento (>= 90% do teto).
# Decisão do usuário (2026-11-13): Sonnet 5.5 para chief e agent; Opus 5.5 fica
# opcional para o chief via AURORA_MODEL_CHIEF=claude-opus-5-5.
AURORA_DEFAULT_MODELS = {
    "chief": "claude-sonnet-5-5",
    "agent": "claude-sonnet-5-5",
    "fast": "claude-haiku-5-5",
}
AURORA_ROLES = ("chief", "agent", "consolidation", "fast")

# Aurora · Cérebro por assinatura (ADR 0022): aliases aceitos pelo `claude --model`
# (ou id completo). consolidation segue o chief.
CLAUDE_CLI_DEFAULT_MODELS = {"chief": "sonnet", "agent": "sonnet", "fast": "haiku"}

MODEL_STRATEGY = {
    "openai": {
        "chief": "gpt-5.6",
        "agent": "gpt-5.6-terra",
        "consolidation": "gpt-5.6",
    },
    "openrouter": {
        "chief": "openai/gpt-5",
        "agent": "openai/gpt-5-mini",
        "consolidation": "openai/gpt-5",
    },
    # Aurora · Cérebro Claude. Defaults conferidos na documentação oficial
    # (platform.claude.com/docs/en/about-claude/models/overview, 2026-11-13).
    # Sobrescreva por papel com AURORA_MODEL_CHIEF/AGENT/FAST.
    "anthropic": {
        "chief": AURORA_DEFAULT_MODELS["chief"],
        "agent": AURORA_DEFAULT_MODELS["agent"],
        "consolidation": AURORA_DEFAULT_MODELS["chief"],
    },
    "nvidia": {
        "chief": "nvidia/nemotron-3-super-120b-a12b",
        "agent": "nvidia/nemotron-3-nano-30b-a3b",
        "consolidation": "nvidia/nemotron-3-super-120b-a12b",
    },
    "compatible": {
        "chief": "default",
        "agent": "default",
        "consolidation": "default",
    },
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://jarvis:jarvis@localhost:5433/jarvis"
    app_env: str = "development"
    log_level: str = "INFO"
    log_format: str = "text"
    # "aurora" (padrão) usa a marca Aurora com especialistas de codinomes originais;
    # "neutral" usa Central com especialistas de nomes puramente funcionais.
    brand_profile: str = "aurora"

    # Provider de LLM: "openrouter" (padrão) ou "anthropic".
    llm_provider: str = DEFAULT_LLM_PROVIDER
    llm_fallback_providers: str = ""
    # Conversa pelos CLIs já autenticados nas contas do usuário (assinatura,
    # não API key). Papéis separados por vírgula: "chief,consolidation".
    # Os 15 turnos de agente ficam de fora por padrão: cada invocação do CLI
    # carrega dezenas de milhares de tokens de contexto e leva ~6s.
    llm_cli_roles: str = ""
    llm_cli_agent: str = "claude"
    # CLI que assume quando TODA a cadeia de provedores falha. Sem isto um erro
    # transitório do provider fazia o agente reportar "LLM indisponível" — e a
    # falha chegava a virar prioridade do dia no briefing.
    llm_cli_fallback: str = ""

    @property
    def cli_roles(self) -> set[str]:
        return {r.strip().lower() for r in self.llm_cli_roles.split(",") if r.strip()}

    llm_request_timeout_seconds: float = 60.0
    llm_routing_strategy: str = "balanced"
    llm_voice_routing_strategy: str = "low-latency"
    semantic_router_model: str = ""
    llm_max_attempts_per_provider: int = 2
    llm_max_output_tokens: int = 4096
    llm_circuit_failure_threshold: int = 3
    llm_circuit_cooldown_seconds: float = 60.0
    ai_credential_master_key: str = ""

    # Integrações pessoais. Client secrets e a chave-mestra ficam somente no
    # ambiente; tokens OAuth são cifrados antes de chegar ao banco.
    integration_credential_master_key: str = ""
    integration_request_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    integration_oauth_state_minutes: int = Field(default=10, ge=1, le=30)
    integration_sync_poll_seconds: float = Field(default=30.0, ge=5, le=3600)
    integration_email_limit: int = Field(default=20, ge=1, le=50)
    integration_email_retention_days: int = Field(default=7, ge=1, le=365)
    integration_email_sync_minutes: int = Field(default=15, ge=5, le=1440)
    integration_calendar_sync_minutes: int = Field(default=10, ge=5, le=1440)
    integration_news_sync_minutes: int = Field(default=30, ge=5, le=1440)

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""

    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant: str = "common"
    microsoft_redirect_uri: str = ""

    # OpenAI Platform. Sessões ChatGPT/Codex não são convertidas em chave de API.
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_chief_model: str = ""
    openai_agent_model: str = ""
    openai_consolidation_model: str = ""

    # Anthropic (Aurora · Cérebro Claude). A chave vive só no .env.
    anthropic_api_key: str = ""
    # Nomes legados (CHIEF_MODEL/AGENT_MODEL/CONSOLIDATION_MODEL) ainda vencem
    # quando preenchidos; o caminho recomendado é AURORA_MODEL_*.
    chief_model: str = ""
    agent_model: str = ""
    consolidation_model: str = ""
    aurora_model_chief: str = AURORA_DEFAULT_MODELS["chief"]
    aurora_model_agent: str = AURORA_DEFAULT_MODELS["agent"]
    aurora_model_fast: str = AURORA_DEFAULT_MODELS["fast"]
    # Teto mensal (US$) da API Anthropic. Alertas em 50/80/100%, degradação
    # para o modelo fast em >= 90% e bloqueio (com fallback ao CLI) em 100%.
    anthropic_monthly_budget_usd: float = Field(default=200.0, ge=0)
    anthropic_max_retries: int = Field(default=3, ge=0, le=8)
    anthropic_retry_base_seconds: float = Field(default=1.0, ge=0, le=30)
    anthropic_prompt_cache_enabled: bool = True
    anthropic_tool_max_iterations: int = Field(default=6, ge=1, le=25)
    # Tabela de preços por modelo (USD/MTok). Vazio = arquivo versionado.
    llm_prices_file: str = ""
    # Conversa da Aurora (V2): janela de histórico em tokens estimados (chars/4); acima dela as
    # mensagens antigas viram resumo (modelo fast). Tamanho máximo da mensagem do usuário em chars.
    aurora_chat_history_tokens: int = Field(default=6000, ge=500, le=100_000)
    aurora_chat_max_chars: int = Field(default=4000, ge=100, le=20_000)
    aurora_chat_max_tokens: int = Field(default=1024, ge=128, le=8192)
    # Chat (voz/cockpit/Telegram): tempo máximo de CADA rodada do CLI/API. Ao estourar, a Aurora responde
    # uma frase curta de erro em vez de travar o cockpit. No canal de voz o laço de ferramentas tem teto menor.
    aurora_chat_timeout_seconds: float = Field(default=30.0, ge=5, le=300)
    aurora_voice_max_iterations: int = Field(default=3, ge=1, le=25)
    # Aurora · Cérebro por assinatura (ADR 0022). claude_cli = assinatura Claude via CLI
    # `claude` (sem custo por token); anthropic_api = Messages API com teto (ADR 0019);
    # auto = tenta o CLI e só cai para a API em cota/indisponibilidade.
    aurora_llm_provider: Literal["claude_cli", "anthropic_api", "auto"] = "claude_cli"
    # Token de `claude setup-token`. Segredo: nunca logado nem exposto em endpoint.
    claude_code_oauth_token: SecretStr = SecretStr("")
    claude_cli_path: str = "claude"
    cli_timeout_seconds: int = Field(default=180, ge=5, le=1800)
    # Alias (sonnet/haiku/opus) ou id completo. Vazio = padrão por papel.
    claude_model_chief: str = ""
    claude_model_agent: str = ""
    claude_model_fast: str = ""
    # Alertas da Aurora: JSONL consumido pelo cockpit/host. AURORA_ALERT_SCRIPT
    # (opcional) só é usado quando o backend roda fora do container.
    alerts_dir: str = "storage/alerts"
    aurora_alert_script: str = ""

    # Meetbot (L6): destino da agenda do dia. Sem token o envio fica desligado.
    meetbot_url: str = "http://host.docker.internal:39173"
    meetbot_agent_token: str = ""

    # Bom dia da Aurora (V6a): resumo da manhã em md/json. Relativo = raiz do projeto.
    briefings_dir: str = "storage/briefings"
    morning_briefing_enabled: bool = True

    # Clima e alertas em tempo real (Open-Meteo + INMET + Defesa Civil/IDAP).
    weather_enabled: bool = True
    weather_city_name: str = "São Paulo"
    weather_uf: str = "SP"
    weather_ibge: str = "3550308"
    weather_lat: float = -23.55
    weather_lon: float = -46.63
    weather_sync_interval_seconds: float = Field(default=600.0, ge=30, le=86400)

    # Descoberta de projetos (D-06): varreduras completas seguidas sem ver o projeto até `nao_encontrado`.
    project_sync_miss_threshold: int = Field(default=2, ge=1, le=10)
    # Gatilhos automáticos (Fase 3): boot (após o atraso, o host agent costuma subir junto) e a cada intervalo.
    project_sync_enabled: bool = True
    project_sync_interval_seconds: float = Field(default=1800.0, ge=300, le=86400)
    project_sync_boot_delay_seconds: float = Field(default=20.0, ge=0, le=600)
    # "Refresh on miss": no máximo uma sincronização a cada janela, quando um nome não é encontrado.
    project_sync_refresh_cooldown_seconds: float = Field(default=300.0, ge=30, le=86400)

    # Disponibilidade (L5): checagem HTTP/TLS dos alvos de config/monitors.yaml, sem LLM.
    uptime_enabled: bool = True
    # Relativo = a partir da raiz do projeto. No compose: /app/config/monitors.yaml.
    uptime_monitors_file: str = "config/monitors.yaml"
    # Periodicidade do laço que decide quais alvos estão vencidos (o intervalo é por alvo).
    uptime_tick_seconds: float = Field(default=15.0, ge=1, le=300)

    # V3: execução via Orca (worker de acompanhamento dos runs e agente padrão do despacho).
    aurora_runs_enabled: bool = True
    aurora_runs_poll_seconds: float = Field(default=120.0, ge=1, le=3600)
    aurora_runs_model: str = "sonnet"
    aurora_runs_effort: str = "medium"
    # Sessão orquestradora: executar tarefa despachada num subagente do Orca (R2, com aprovação humana).
    aurora_session_execution_enabled: bool = False
    # Estúdio de Prompt (ADR 0027): cópia somente leitura das skills usadas como rubrica (mantida por
    # scripts/sync-studio-skills.sh). Relativo = raiz do projeto.
    studio_skills_dir: str = "storage/studio-skills"
    # Retenção das rodadas do Estúdio (v2): passados N dias, `aurora_studio_rounds` perde o texto sensível (prompt,
    # instrução, apontamentos) e a descrição original da sessão é substituída por um marcador. 0 desliga a rotina.
    studio_rounds_retention_days: int = Field(default=90, ge=0, le=3650)
    # Streaming parcial do texto do consolidador (Opus) pelo SSE do Estúdio; false volta ao comportamento sem stream.
    studio_stream_partial_enabled: bool = True
    # Máximo de streams SSE do Estúdio abertos ao mesmo tempo por usuário; acima disso a rota responde 429.
    studio_sse_max_streams_per_user: int = Field(default=3, ge=1, le=50)

    # V5: push de branch `aurora/*` executado pela Aurora SÓ após aprovação humana assinada. Desligado por
    # padrão; vale no backend e no host agent (que lê a chave do .env via host_agent_runner).
    aurora_git_push_enabled: bool = False

    # Agentes locais por aplicativo (ADR 0026): executados pelo host agent, desligados por padrão. As flags por
    # agente (`LOCAL_AGENT_<ID>_ENABLED`) são lidas direto do ambiente pelo manifesto.
    local_agents_enabled: bool = False
    # Validade do pedido R2 pendente de aprovação por voz (RF-17).
    local_agent_pending_ttl_seconds: int = 60
    # Janela mínima para aceitar um "confirma" por voz: duração estimada da pergunta (caracteres / cps) + folga.
    # Evita que o eco do próprio TTS aprove a ação.
    local_agent_speech_chars_per_second: float = 14.0
    local_agent_approval_grace_seconds: float = 1.5

    # --- Aurora F: proatividade/sinais ---
    # Sinais externos (Hermes/Iara/scripts) em JSONL; relativo = raiz do projeto.
    signals_dir: str = "storage/signals"
    # Heartbeat (sem LLM): junta sinais, agenda e alertas e decide o que interrompe.
    aurora_heartbeat_enabled: bool = True
    aurora_heartbeat_interval_seconds: float = Field(default=300.0, ge=1, le=3600)
    aurora_heartbeat_dedupe_ttl_hours: float = Field(default=48.0, ge=1, le=720)
    # Resumo de fim de expediente (18:10, seg-sex) em storage/briefings/YYYY-MM-DD-fim.md.
    aurora_endofday_enabled: bool = True

    # --- Segurança V5 (aurora_policy/injection_guard) ---
    # Nonce de aprovação assinada persistido no Postgres (uso único entre reinícios).
    # Falso = só anti-replay em memória (testes/host agent sem banco).
    approval_nonce_persist: bool = True
    # --- Aurora Telegram ---
    # Bot por long polling (sem webhook). Sem token o worker fica desligado.
    telegram_bot_token: SecretStr = SecretStr("")
    # IDs numéricos separados por vírgula. Vazio = o bot não responde a ninguém.
    telegram_allowed_chat_ids: str = ""
    # Segredo do HMAC dos botões Aprovar/Ajustar/Recusar. Sem ele, o bot não envia botões.
    telegram_callback_secret: SecretStr = SecretStr("")
    telegram_poll_timeout_seconds: int = Field(default=25, ge=1, le=50)
    telegram_alerts_enabled: bool = True
    telegram_alerts_poll_seconds: float = Field(default=30.0, ge=5, le=3600)

    # OpenRouter (compatível com a API da OpenAI).
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_chief_model: str = ""
    openrouter_agent_model: str = ""
    openrouter_consolidation_model: str = ""

    # NVIDIA API Catalog / NIM, compatível com Chat Completions da OpenAI.
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_chief_model: str = ""
    nvidia_agent_model: str = ""
    nvidia_consolidation_model: str = ""

    # Endpoint genérico compatível com OpenAI. Desabilitado por padrão; pode
    # operar sem chave para servidores estritamente locais.
    compatible_enabled: bool = False
    compatible_api_key: str = ""
    compatible_base_url: str = "http://127.0.0.1:11434/v1"
    compatible_chief_model: str = ""
    compatible_agent_model: str = ""
    compatible_consolidation_model: str = ""
    compatible_allowed_hosts: str = "127.0.0.1,localhost,host.docker.internal"

    frontend_origin: str = "http://localhost:5173"
    reports_dir: str = "storage/reports"
    # Relatórios diários do Radar IA gravados por um cron externo (somente leitura).
    radar_ia_dir: str = "storage/radar-ia"
    # Agenda do Outlook (JSONs de um coletor externo, somente leitura) e intervalo do sync.
    agenda_dir: str = "storage/agenda"
    # Minutos entre releituras do snapshot (sync para o banco); 0 desliga o worker.
    agenda_sync_interval_minutes: int = Field(default=15, ge=0, le=1440)
    exports_dir: str = "storage/exports"
    obsidian_enabled: bool = True
    obsidian_vault_dir: str = "storage/obsidian"
    # Vault pessoal opcional, consultado estritamente em modo somente leitura.
    # Ele é separado do vault interno acima para impedir escrita acidental.
    obsidian_external_vault_dir: str = ""
    obsidian_external_max_notes: int = Field(default=2000, ge=1, le=10000)
    obsidian_external_max_file_bytes: int = Field(default=524_288, ge=1024, le=5_242_880)

    # Auth/RBAC. Em produção, defina AUTH_JWT_SECRET e crie o admin por env
    # ou pelo endpoint de bootstrap antes de expor o serviço.
    auth_enabled: bool = True
    auth_jwt_secret: str = ""
    auth_access_token_minutes: int = 30
    auth_refresh_token_days: int = 14
    auth_refresh_cookie_name: str = "aurora.refresh_token"
    auth_cookie_secure: bool = False
    auth_bootstrap_token: str = ""
    auth_bootstrap_email: str = ""
    auth_bootstrap_password: str = ""
    auth_bootstrap_name: str = "Owner"

    # Pasta dos arquivos de referência (seed/goals). Override em container.
    reference_dir: str = ""

    # --- Voz: Kokoro local (principal, offline) com edge-tts da Microsoft como reserva ---
    # Motor principal: "kokoro" (padrão) ou "edge". O outro vira reserva automática.
    aurora_tts_engine: Literal["kokoro", "edge"] = "kokoro"
    # Servidor Kokoro-FastAPI (serviço `kokoro` do docker-compose), API compatível com OpenAI.
    aurora_tts_kokoro_url: str = "http://kokoro:8880"
    # Voz pt-BR do Kokoro para a Aurora: pf_dora (feminina), pm_alex ou pm_santa (masculinas).
    aurora_tts_kokoro_voice: str = "pf_dora"
    # Teto de uma síntese no Kokoro (CPU); acima disso cai na reserva.
    aurora_tts_kokoro_timeout_seconds: int = Field(default=20, ge=1, le=60)
    # Voz edge-tts da Aurora; os demais agentes têm perfil próprio em tts_edge.AGENT_PROFILES.
    # Só vozes neurais são aceitas (nome terminado em "Neural"). O texto falado sai da máquina.
    aurora_tts_voice: str = "pt-BR-ThalitaMultilingualNeural"
    # Orçamento total do edge por frase (inclui retries rápidos em falha de conexão). Mantenha abaixo
    # do timeout do cliente web (20 s).
    aurora_tts_timeout_seconds: int = Field(default=18, ge=1, le=60)
    # Cache em memória de áudio para frases repetidas (0 desliga).
    aurora_tts_cache_max_entries: int = Field(default=64, ge=0, le=1024)
    # Aquece os motores no boot (voz da Aurora + frases fixas no cache); best-effort.
    aurora_tts_warmup: bool = True
    # ffmpeg (libopus) converte o áudio para OGG/Opus no envio ao Telegram.
    aurora_tts_ffmpeg_bin: str = "ffmpeg"
    aurora_tts_ffmpeg_timeout_seconds: int = Field(default=20, ge=1, le=120)

    # STT local opcional. Áudio é processado em arquivo temporário e apagado;
    # o frontend mantém Web Speech como fallback quando indisponível.
    local_stt_enabled: bool = False
    local_stt_model: str = "base"
    # auto = cuda se disponível (senão cpu); cuda; cpu.
    local_stt_device: str = "auto"
    # vazio/auto = float16 em cuda, int8 em cpu; valor explícito é respeitado.
    local_stt_compute_type: str = ""
    local_stt_language: str = "pt"
    local_stt_initial_prompt: str = (
        "Aurora, Obra.i, Claude Code, Cloud Code, Codex, OpenRouter, "
        "Personal Command Center, Morning Digest, Conselho Diário"
    )
    local_stt_model_dir: str = "storage/whisper"
    local_stt_max_audio_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    local_stt_timeout_seconds: int = Field(default=15, ge=5, le=300)
    local_stt_max_concurrency: int = Field(default=1, ge=1, le=4)
    local_stt_beam_size: int = Field(default=2, ge=1, le=5)
    # Threads de CPU do CTranslate2 (0 = padrão da lib, 4). Default: min(núcleos, 8); acima de 8 piorou no benchmark.
    local_stt_cpu_threads: int = Field(default_factory=lambda: min(os.cpu_count() or 4, 8), ge=0, le=64)
    # Pré-carrega o modelo e roda uma inferência curta no boot (em background), para a
    # primeira transcrição não estourar o timeout do cliente. Só vale com STT habilitado.
    local_stt_warmup: bool = True
    # VAD do Silero. Sem estes controles o filtro era parede fixa: com microfone
    # de ganho baixo ele descartava 100% do audio e o Whisper nunca via fala.
    local_stt_vad_enabled: bool = True
    local_stt_vad_threshold: float = 0.5
    local_stt_vad_min_silence_ms: int = Field(default=500, ge=100, le=3000)
    local_stt_vad_speech_pad_ms: int = Field(default=250, ge=0, le=1000)
    # Anti-loop do Whisper (ex.: "Abra" repetido 7x). Segmento com taxa de compressão acima do limite é
    # redecodificado com a próxima temperatura; penalidade e n-grama travam a repetição na origem;
    # silêncio longo dentro de segmento suspeito é descartado (exige word_timestamps; 0 desliga).
    local_stt_compression_ratio_threshold: float = Field(default=2.0, ge=1.0, le=5.0)
    local_stt_repetition_penalty: float = Field(default=1.1, ge=1.0, le=2.0)
    local_stt_no_repeat_ngram_size: int = Field(default=4, ge=0, le=10)
    local_stt_hallucination_silence_seconds: float = Field(default=2.0, ge=0.0, le=30.0)
    # --- STT GPU (Tarefa D) ---
    # LOCAL_STT_DEVICE=cuda explícito sem GPU/libs: true cai para CPU (log de erro),
    # false responde 503 até a GPU voltar.
    local_stt_cuda_fallback_cpu: bool = True

    # Runtime dos agentes: evita turnos pendurados e registra tempo por agente.
    agent_turn_timeout_seconds: int = 30
    agent_runtime_max_attempts: int = 2
    # Limite de turnos de especialistas que podem consumir LLM em um briefing
    # amplo. Especialistas fora do orçamento continuam visíveis em modo
    # determinístico, usando somente fatos do próprio contexto.
    briefing_max_llm_agent_calls: int = 8
    briefing_quality_gate_enabled: bool = True
    agent_summary_max_chars: int = 1200
    agent_action_max_chars: int = 500
    briefing_lease_seconds: int = 45
    briefing_dispatch_interval_seconds: float = 2.0
    briefing_shutdown_grace_seconds: float = 5.0
    agent_context_memory_limit: int = 8
    memory_working_limit: int = 5
    memory_short_term_limit: int = 6
    memory_summary_max_chars: int = 520
    memory_retrieval_pool: int = 160
    prompt_context_project_limit: int = 8
    prompt_context_task_limit: int = 12
    prompt_context_goal_limit: int = 6
    prompt_context_memory_limit: int = 8
    prompt_context_max_chars: int = 9000
    llm_cache_enabled: bool = True
    llm_cache_ttl_seconds: int = 600
    llm_cache_max_entries: int = 512

    @property
    def reference_path(self) -> Path:
        if self.reference_dir.strip():
            return Path(self.reference_dir)
        return PROJECT_ROOT / "docs" / "reference"

    @property
    def provider(self) -> str:
        provider = self.llm_provider.strip().lower() or DEFAULT_LLM_PROVIDER
        return provider if provider in MODEL_STRATEGY else DEFAULT_LLM_PROVIDER

    def _model_for(self, role: str) -> str:
        return self.model_for_provider(self.provider, role)

    def model_for_provider(self, provider: str, role: str) -> str:
        normalized = provider.strip().lower()
        if normalized not in MODEL_STRATEGY:
            normalized = DEFAULT_LLM_PROVIDER
        configured_by_provider = {
            "openai": {
                "chief": self.openai_chief_model,
                "agent": self.openai_agent_model,
                "consolidation": self.openai_consolidation_model,
            },
            "openrouter": {
                "chief": self.openrouter_chief_model,
                "agent": self.openrouter_agent_model,
                "consolidation": self.openrouter_consolidation_model,
            },
            "anthropic": {
                "chief": self.chief_model.strip() or self.aurora_model_chief,
                "agent": self.agent_model.strip() or self.aurora_model_agent,
                "consolidation": self.consolidation_model.strip() or self.aurora_model_chief,
            },
            "nvidia": {
                "chief": self.nvidia_chief_model,
                "agent": self.nvidia_agent_model,
                "consolidation": self.nvidia_consolidation_model,
            },
            "compatible": {
                "chief": self.compatible_chief_model,
                "agent": self.compatible_agent_model,
                "consolidation": self.compatible_consolidation_model,
            },
        }
        configured = configured_by_provider[normalized][role]
        return configured.strip() or MODEL_STRATEGY[normalized][role]

    def api_key_for_provider(self, provider: str) -> str:
        return {
            "openai": self.openai_api_key,
            "openrouter": self.openrouter_api_key,
            "anthropic": self.anthropic_api_key,
            "nvidia": self.nvidia_api_key,
            "compatible": self.compatible_api_key,
        }.get(provider.strip().lower(), "").strip()

    def base_url_for_provider(self, provider: str) -> str:
        return {
            "openai": self.openai_base_url,
            "openrouter": self.openrouter_base_url,
            "nvidia": self.nvidia_base_url,
            "compatible": self.compatible_base_url,
        }.get(provider.strip().lower(), "").rstrip("/")

    def provider_enabled(self, provider: str) -> bool:
        normalized = provider.strip().lower()
        if normalized == "compatible":
            return self.compatible_enabled
        return bool(self.api_key_for_provider(normalized))

    @property
    def provider_order(self) -> list[str]:
        ordered = [self.provider]
        for item in self.llm_fallback_providers.split(","):
            provider = item.strip().lower()
            if provider in MODEL_STRATEGY and provider not in ordered:
                ordered.append(provider)
        return ordered

    @property
    def llm_enabled(self) -> bool:
        """False → engine roda em modo degradado (ADR 0003)."""
        return any(self.provider_enabled(provider) for provider in self.provider_order)

    def aurora_model_for(self, role: str) -> str:
        """Modelo Anthropic do papel da Aurora (inclui o papel "fast")."""
        if role == "fast":
            return self.aurora_model_fast.strip() or AURORA_DEFAULT_MODELS["fast"]
        if role not in AURORA_ROLES:
            raise ValueError(f"papel inválido: {role}")
        return self.model_for_provider("anthropic", role)

    def claude_model_for(self, role: str) -> str:
        """Modelo do CLI `claude` por papel (consolidation segue o chief)."""
        if role not in AURORA_ROLES:
            raise ValueError(f"papel inválido: {role}")
        if role == "fast":
            return self.claude_model_fast.strip() or CLAUDE_CLI_DEFAULT_MODELS["fast"]
        if role == "agent":
            return self.claude_model_agent.strip() or CLAUDE_CLI_DEFAULT_MODELS["agent"]
        return self.claude_model_chief.strip() or CLAUDE_CLI_DEFAULT_MODELS["chief"]

    @property
    def uptime_monitors_path(self) -> Path:
        p = self.uptime_monitors_file
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def studio_skills_path(self) -> Path:
        p = self.studio_skills_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def signals_path(self) -> Path:
        p = self.signals_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def telegram_allowed_chats(self) -> frozenset[int]:
        ids: set[int] = set()
        for part in self.telegram_allowed_chat_ids.replace(";", ",").split(","):
            part = part.strip()
            if part.lstrip("-").isdigit():
                ids.add(int(part))
        return frozenset(ids)

    @property
    def alerts_path(self) -> Path:
        p = self.alerts_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def active_chief_model(self) -> str:
        return self._model_for("chief")

    @property
    def active_agent_model(self) -> str:
        return self._model_for("agent")

    @property
    def active_consolidation_model(self) -> str:
        return self._model_for("consolidation")

    @property
    def reports_path(self) -> str:
        """reports_dir resolvido de forma absoluta a partir da raiz do projeto."""
        p = self.reports_dir
        return p if os.path.isabs(p) else str(PROJECT_ROOT / p)

    @property
    def radar_ia_path(self) -> Path:
        """radar_ia_dir resolvido de forma absoluta a partir da raiz do projeto."""
        p = self.radar_ia_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def agenda_path(self) -> Path:
        """agenda_dir resolvido de forma absoluta a partir da raiz do projeto."""
        p = self.agenda_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def obsidian_vault_path(self) -> Path:
        p = self.obsidian_vault_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def obsidian_external_vault_path(self) -> Path | None:
        p = self.obsidian_external_vault_dir.strip()
        if not p:
            return None
        return Path(p).expanduser() if os.path.isabs(p) else PROJECT_ROOT / p

    @property
    def local_stt_model_path(self) -> Path:
        p = self.local_stt_model_dir
        return Path(p) if os.path.isabs(p) else PROJECT_ROOT / p


@lru_cache
def get_settings() -> Settings:
    return Settings()
