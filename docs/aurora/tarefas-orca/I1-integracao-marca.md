Você está no repositório da Aurora. Responda e commite em PT-BR. Leia CLAUDE.md e AGENTS.md.

TAREFA I1: INTEGRAÇÃO VISUAL + MARCA AURORA + DEPLOY DO FRONTEND

O Usuário abriu o cockpit e ainda vê o Aurora antigo: "AURORA", "NEURAL COMMAND NEXUS", "ADAPTIVE ORCHESTRATION CORE" e o núcleo com botão de power. Corrija isso e coloque no ar.

1. Esta worktree nasceu de feat/aurora-claude (cérebro Claude já em produção). Faça `git merge --no-ff feat/aurora-orb`. Essa branch traz o componente AuroraOrb (esfera holográfica em three.js) no lugar do ReactiveVoiceCore. Resolva conflitos, se houver.
2. Marca AURORA:
   - Em frontend/src/config/brand (e no equivalente do backend, se existir, com BRAND_PROFILE), crie o perfil "aurora": nome "Aurora", stylizedName "AURORA", textos em PT-BR e sem jargão em inglês.
   - Exemplos de textos: subtítulo "Assistente operacional do usuário"; status "Núcleo", "Voz", "Execuções", "Segurança".
   - Remova "NEURAL COMMAND NEXUS", "ADAPTIVE ORCHESTRATION CORE", "VOICE INTELLIGENCE ONLINE" e "SECURE LOCAL CHANNEL" (troque por equivalentes curtos em PT-BR ou retire).
   - Faça grep por "AURORA", "Aurora" e "Aurora" no frontend e troque os textos visíveis ao usuário pela marca do perfil, sem renomear identificadores de código à toa.
   - A tela de boot (hud/BootOverlay.tsx) e o Modo imersivo (pages/Hud.tsx) devem mostrar a AuroraOrb em destaque, sem o botão de power no centro. A ativação passa a ser clicar na esfera ou na tecla Espaço, com aria-label.
   - O título da aba do navegador passa a ser "Aurora".
3. Defina BRAND_PROFILE=aurora:
   - no .env.example;
   - no arquivo /home/user/Pessoal/aurora/.env. Só essa linha: edite ou adicione, sem tocar em mais nada nem imprimir o arquivo.
4. Corrija o teste instável do BootOverlay: localStorage indefinido no Node 24 ao importar lib/api.ts. Rode-o isolado 15 vezes seguidas para provar.
5. Validação:
   - frontend: vitest completo, lint, prettier --check e build;
   - backend: pytest completo, se você tocou no backend.
   - Relate os números reais.
6. DEPLOY SÓ DO FRONTEND, a partir desta worktree:
   - Comando: `docker compose -p aurora --env-file /home/user/Pessoal/aurora/.env -f docker-compose.yml up -d --build --no-deps frontend`
   - O backend NÃO pode ser recriado daqui: os volumes relativos apontariam para a pasta errada.
   - Depois confira:
     - `curl -s http://127.0.0.1:56173/ | grep -i aurora`;
     - no Chrome local (http://localhost:56173/cockpit/immersive), por screenshot, que aparece a esfera e a marca AURORA. Use o Playwright do projeto, se houver, ou um script headless.
   - Salve os screenshots em /home/user/.hermes/plans/2026-11-13-retomada/sketches/shots/deploy-aurora-*.png
7. Commit nesta branch, sem push. Resumo final de 10 linhas.

Arquivos proibidos: os que as tarefas paralelas L1 (menu: AppLayout.tsx, router.tsx, Dashboard.tsx, cockpitCards.ts), L2+L3 e V0+V1 (backend) estão mexendo. Se precisar tocar num texto de marca dentro deles, faça a menor mudança possível e cite no resumo.
