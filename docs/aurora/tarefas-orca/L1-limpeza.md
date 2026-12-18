Você está no repositório da Aurora (assistente operacional do usuário). Responda e commite em PT-BR, no estilo do repo. Leia CLAUDE.md e AGENTS.md primeiro.

TAREFA L1: LIMPEZA DO MENU E DO COCKPIT (só frontend, com testes)

Contexto: o plano completo está em /home/user/.hermes/plans/2026-11-13-retomada/Aurora-AURORA-PLANO.md (seção 2, Inventário). Leia antes.

1. Tirar do menu (frontend/src/components/AppLayout.tsx), das rotas (frontend/src/router.tsx) e do cockpit (frontend/src/pages/Dashboard.tsx e frontend/src/config/cockpitCards.ts):
   - E-mails (/emails, card "Caixa de entrada")
   - Notícias (/news, card "Radar de notícias")
   - Morning Digest (/digest) e card "Morning Jest"
   - Briefing (/briefing)
   - Squads (/squads e /squads/runs/:runId)
   - Analista Instagram (/instagram-analyst)
   - Prompt Builder (/prompt-builder)
   Rotas removidas redirecionam para /cockpit. Também apague as páginas, os componentes que ficaram sem uso e os testes deles. Não mexa no backend nesta tarefa.
2. Colocar o card Radar IA (frontend/src/components/cockpit/RadarIaPanel.tsx, que hoje só está no Hud.tsx do Modo imersivo) também no Cockpit (Dashboard), como card em cockpitCards com id "radar-ia", ordem logo depois de Tarefas e destacado por padrão. As preferências antigas salvas no localStorage com ids removidos não podem quebrar a tela; trate a migração.
3. Renomear rótulos:
   - "Processos" → "Execuções" (só o rótulo e o título por enquanto)
   - "Capacidades" → "Aurora"
   - "Performance" → "Custos & uso"
   - "Modo imersivo" → "Falar com a Aurora"
4. NÃO mexa em frontend/src/components/VoiceOrb.tsx, ReactiveVoiceCore.tsx nem hud/BootOverlay.tsx: outra tarefa está trocando o globo de voz em paralelo.
5. Validação obrigatória, com os números reais no final:
   - npm run lint
   - prettier --check (se o projeto usar)
   - vitest completo
   - npm run build
   Corrija os testes que referenciam telas removidas sem perder a cobertura das telas que ficam.
6. Commits pequenos e claros nesta branch. Sem push.
7. Ao terminar, escreva um resumo de 10 linhas: o que saiu, o que mudou, os números dos testes e os riscos.
