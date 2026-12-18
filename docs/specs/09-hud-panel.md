# Spec 09 — Painel HUD "AURORA" (cockpit)

Redesign da experiência central inspirado no HUD do Pilar (referência visual enviada pelo usuário). Substitui/complementa o Dashboard atual por um **cockpit** com orb central de voz e os agentes em destaque embaixo.

## Layout (3 colunas)

```txt
┌── Topbar: AURORA ● Online | relógio + data | clima | ⚙ ───────────┐
│ ESQUERDA (widgets)   │   CENTRO (orb)         │  DIREITA (conversa)     │
│  System Stats        │   ORB de voz animado   │  Conversation (chat)    │
│  Weather             │   "Listening…" / state │  histórico + input      │
│  (Camera — futuro)   │                        │                         │
│  System Uptime       │   AGENT DOCK (16) ↓     │                         │
└── Agent Dock: bolinhas dos 16 agentes com ícone, na base ───────────────┘
```

## Agent Dock (destaque do pedido)

- Faixa inferior com **16 "bolinhas"**, uma por agente, cada uma com o **ícone do agente** e cor temática.
- Estado visual por agente: `idle` (aguardando), `speaking` (ativo no briefing, pulsa na cor), `done`.
- Hover → nome + papel. Clique → fala/expande o card daquele agente.
- Durante o briefing, a bolinha do agente "ativo" acende em sequência (sincronizado com TTS/SSE).

## Orb central

Reusa o `VoiceOrb` (spec 08), ampliado: anéis concêntricos estilo reator, legenda de estado ("Listening for wake word…", "Processando…", "Agente respondendo…").

## Widgets

- **System Stats / Uptime:** métricas locais. No MVP podem ser mockadas/estáticas ou de um endpoint simples; dados reais de máquina ficam para a fase de tools (roadmap).
- **Weather:** opcional, via API pública depois; placeholder no MVP.
- **Camera:** placeholder desligado (futuro).
- **Conversation:** chat lateral reaproveitando o fluxo de briefing/voz; "Aurora backend offline" quando a API não responde.

## Princípios visuais (skill ui-ux-pro-max + frontend-design)

- Dark HUD, acentos ciano/azul-neon, tipografia monoespaçada, linhas finas e cantos sutis.
- Glassmorphism leve nos cards, glow nos elementos ativos, micro-animações (Framer Motion).
- Responsivo: em telas estreitas as colunas empilham; o Agent Dock vira scroll horizontal.

## Escopo

- **Agora (este redesign):** topbar, orb central, **Agent Dock com os 16 agentes**, widgets com dados mock/estáticos, chat lateral integrado ao briefing/voz.
- **Futuro:** métricas reais de sistema, clima real, câmera, e **controle de tela/browser** (ver Spec 10).
