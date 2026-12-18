# Spec 10 — Controle de Tela / Navegador

Ideia do usuário: o Aurora poder **abrir o navegador, navegar e levantar dados**, com **URLs por projeto** cadastradas. Os navegadores já estão conectados às ferramentas; o Aurora abriria e traria informações.

> **Status atual:** camada única de ferramentas operacionais implementada para browser, leitura visual/OCR e inventário de janelas. Controle profundo de mouse/teclado nativo permanece bloqueado até existir agente desktop nativo com permissão explícita.

## Casos de uso

- Em cada **projeto**, cadastrar URLs pertinentes (dashboard, repo, métricas, painel do cliente).
- Comando: "Aurora, abra o InfraVision" → abre as URLs do projeto.
- "Aurora, levante os dados de X" → abre, extrai informação autorizada e resume.

## Abordagens candidatas (a avaliar)

| Abordagem | Prós | Contras |
|---|---|---|
| **Abrir URL no browser do usuário** (link/protocolo no frontend) | simples, seguro, usa confirmação | sem extração automática |
| **Playwright / CDP** (browser controlado) | navega e extrai dados | precisa instalar extra e habilitar flag |
| **Extensão de navegador** | usa a aba logada do usuário | mais engenharia; permissões |
| **Captura de tela + LLM visão/OCR** | lê o que está na tela | exige permissão do usuário e provider com visão |

## Endpoints atuais

- `GET /api/automations/tools/status`: catálogo único de ferramentas, risco, confirmação e disponibilidade.
- `POST /api/automations/tools/execute`: ponto único de execução para `browser.*` e `desktop.*`, com política de permissão centralizada.
- `POST /api/automations/browser/open-url`: valida URL http/https, exige confirmação para URL externa e retorna alvo aprovado.
- `POST /api/automations/apps/open`: resolve apps permitidos por protocolo/URL (`vscode`, `browser`) sem executar shell no servidor.
- `POST /api/automations/screen/describe`: descreve captura enviada pelo frontend via LLM de visão; imagem não é persistida.
- `POST /api/automations/screen/ocr`: OCR visual seguro por LLM de visão, mascarando segredos por instrução de sistema.
- `GET /api/automations/desktop/windows?confirmed=true`: lista janelas via `wmctrl -lx` quando `DESKTOP_AUTOMATION_ENABLED=true`.
- `POST /api/automations/browser/act`: controla Playwright quando `BROWSER_AUTOMATION_ENABLED=true`; quando desabilitado, retorna 503 com instrução de configuração.

## Ferramentas

Browser:

- `browser.open`
- `browser.navigate`
- `browser.search`
- `browser.fill`
- `browser.click`
- `browser.press`
- `browser.read`
- `browser.test_smoke`

Desktop:

- `desktop.read_screen`
- `desktop.ocr`
- `desktop.visual_context`
- `desktop.list_windows`
- `desktop.mouse` e `desktop.keyboard` existem no catálogo, mas ficam desabilitadas por segurança.

## Restrições de segurança (obrigatórias)

Tudo passa pelo SecurityGuard / fluxo `observar → analisar → sugerir → confirmar → executar → registrar`:

- **Nunca** burlar login/MFA/captcha, coletar cookies/senhas, ou scraping agressivo (ver Spec 05).
- Abrir URL e extrair dado **autorizado** é permitido **com confirmação**.
- Ação de "abrir navegador" deve ser confirmada pelo usuário e registrada.
- Texto digitado por automação não deve aparecer em logs; auditoria salva apenas o tamanho.
- Ações visuais de desktop exigem confirmação explícita.
- Cliques em alvos com termos destrutivos (`delete`, `excluir`, `pagar`, `comprar`, `submit`, `salvar`) exigem confirmação.
- `Enter` em automação de formulário exige confirmação porque pode submeter dados.
- Mouse/teclado nativo do desktop não é executado por esta fase.

## Modelo de dados (incremento futuro)

- `projects.urls`: lista de `{label, url}` por projeto. (Hoje o projeto já tem `next_action`; adicionar campo `urls jsonb`.)

## Faseamento

1. **Fase A (simples):** campo de URLs no projeto + botão/voz "abrir" via frontend. Sem extração automática.
2. **Fase B:** Playwright opcional em container/host controlado, com confirmação e evidência. (Implementado como `browser.*`.)
3. **Fase C:** desktop agent nativo para abrir apps/janelas locais com permissionamento por ação. (Parcial: `desktop.list_windows` via `wmctrl`.)
4. **Fase D:** extensão de navegador para operar abas logadas com escopo explícito.
