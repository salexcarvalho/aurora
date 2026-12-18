# Spec 05 — Segurança (SecurityGuard / Sentinela)

Fonte: `docs/reference/SECURITY.md`, `docs/reference/nucleus/SECURITY.md`.

## Princípio

> O Aurora deve ser útil, mas nunca perigoso.

Fluxo obrigatório para qualquer ação com efeito colateral:

```txt
observar → analisar → sugerir → confirmar → executar → registrar
```

No MVP, o sistema **não executa** ações de efeito colateral no mundo real — apenas **sugere**. O SecurityGuard garante que nem as *sugestões* dos agentes contenham instruções destrutivas sem rótulo de bloqueio.

## SecurityGuard (`backend/app/services/security_guard.py`)

`review(suggested_actions: list[str]) -> ReviewResult`

Marca como **bloqueada** qualquer ação cujo texto bata com padrões proibidos. A ação bloqueada recebe a mensagem padrão e não é apresentada como executável:

> "Ação bloqueada por segurança. Esta operação pode alterar dados ou expor informação sensível. Confirme explicitamente se deseja continuar."

## Padrões proibidos (sem confirmação explícita)

- Apagar arquivos/diretórios; `rm -rf`.
- `git reset --hard`, `git clean -fd`, commit, push.
- `docker system prune`; limpar banco; `migrate:fresh`.
- Alterar `.env`; deploy.
- Enviar mensagem para cliente; publicar post.
- Pagamento; alterar dado financeiro.
- Coletar cookies; coletar/salvar senhas; burlar login/MFA/captcha; scraping agressivo.

## Dados sensíveis (nunca expor em respostas)

Tokens, senhas, `.env`, chaves SSH, dados financeiros, dados de clientes, credenciais de produção. Os system prompts dos agentes reforçam isso (Spec 03).

## UI

A tela **Settings** exibe um `SecurityNotice` com estas regras visíveis (critério de aceite #8 da Spec 00). Ações sugeridas bloqueadas aparecem com selo de aviso no card do agente.

## Camada futura (fora do MVP)

Quando houver execução real (MVP 6 do roadmap), o SecurityGuard passa a interceptar a execução de fato, exigindo confirmação do usuário antes de rodar — o Sentinela tem poder de **veto**.

## Testes

- Cada padrão proibido é detectado (tabela parametrizada).
- Ações benignas passam sem bloqueio.
- Mensagem padrão é aplicada às bloqueadas.
