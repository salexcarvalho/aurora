# Instagram Content Analyst Spec

**Status:** Complete
**Created:** 2026-07-19
**Owner agent:** Eco (domínio Social Media)

## User story

Como proprietário do Aurora, quero importar métricas observadas de perfis de IA
e desenvolvimento de software e receber um relatório semanal comparável, para
decidir o que publicar com base em evidência.

## Acceptance criteria

- [x] Entrevista e cinco a quinze referências ficam persistidas por usuário.
- [x] Importação JSON/CSV/manual valida, trunca e deduplica posts.
- [x] Medianas nunca misturam perfil ou formato.
- [x] Outliers, alcance, badges, temas, formatos, lacunas e ideias são locais e
      reproduzíveis.
- [x] Rodadas anteriores alimentam deltas semanais.
- [x] Dados faltantes, posts imaturos e baixa confiança aparecem claramente.
- [x] Conteúdo externo não chama LLM, ferramentas ou automações nesta versão.
- [x] Interface responsiva e acessível cobre configuração, coleta e relatório.
- [x] Backend, frontend, migração e documentação possuem testes/validação.

## Out of scope

- Login por senha/cookie, scraping embutido e contorno de proteção do Instagram.
- Curtir, comentar, publicar, enviar DM ou alterar qualquer dado na plataforma.
- Inferir métricas ocultas ou preencher números ausentes.
