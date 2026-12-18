# SECURITY.md — Segurança

## Princípio

O Aurora deve ser útil, mas nunca perigoso.

Fluxo obrigatório:

```txt
observar → analisar → sugerir → confirmar → executar → registrar
```

## Proibido sem confirmação

- apagar arquivos;
- apagar diretórios;
- `rm -rf`;
- `git reset --hard`;
- `git clean -fd`;
- `docker system prune`;
- `migrate:fresh`;
- limpar banco;
- alterar `.env`;
- fazer commit;
- fazer push;
- fazer deploy;
- enviar mensagem para cliente;
- publicar post;
- realizar pagamento;
- alterar dado financeiro;
- coletar cookies;
- coletar senhas.

## Navegador

Permitido:

- orientar o usuário;
- analisar print autorizado;
- sugerir export CSV;
- sugerir API oficial.

Proibido:

- burlar login;
- burlar MFA;
- burlar captcha;
- extrair cookies;
- salvar senhas;
- scraping agressivo.

## Dados sensíveis

Proteger:

- tokens;
- senhas;
- `.env`;
- chaves SSH;
- dados financeiros;
- dados de clientes;
- informações pessoais;
- credenciais de produção.

## Agente de veto

O Sentinela pode bloquear qualquer ação.

Mensagem padrão:

```txt
Ação bloqueada por segurança. Esta operação pode alterar dados ou expor informação sensível. Confirme explicitamente se deseja continuar.
```
