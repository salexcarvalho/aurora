# ADR 0013 — Cockpit unificado e workspaces locais seguros

**Status:** Aceito
**Data:** 2026-07-14
**Supersede parcialmente:** ADR 0012 (separação entre painel inicial e cockpit de voz)

## Contexto

O produto possui um dashboard diário e um HUD de voz separados. A duplicação
fragmenta tarefas, briefing e integrações pessoais; o HUD ainda reserva a maior
parte da tela para um orb. A automação WSL valida diretórios, porém o alias
`cloud-code` representa incorretamente a extensão Google Cloud Code. O requisito
atual define “Cloud Code” como Claude Code da Anthropic.

Não há uma fonte chamada Morning Jest no repositório. Morning Digest é um módulo
existente e distinto. Também não foi localizado um vault Obsidian externo; o
diretório `storage/obsidian` é a base Markdown gerenciada pelo próprio Aurora.

## Decisão

1. A rota `/` será o Cockpit e combinará cards e um campo de comando compacto.
   O HUD existente continuará disponível em `/cockpit/immersive` durante a
   migração.
2. Os seis cards serão declarados em um registro tipado: tarefas, briefing,
   agenda, e-mails, notícias e Morning Jest. Ordem e quatro destaques serão
   preferências locais reversíveis. Cada card terá consulta, erro e atualização
   independentes.
3. Morning Jest terá estado explícito de fonte não configurada. Nenhum conteúdo
   de Morning Digest será reutilizado sob outro nome.
4. Texto e STT produzirão uma transcrição revisável. Intenções estruturadas
   poderão navegar, consultar dados, criar tarefas e abrir workspaces; texto
   reconhecido nunca será encaminhado diretamente ao shell.
5. Projetos locais serão descobertos somente dentro de raízes configuradas,
   ignorando dependências, builds, caches, binários, arquivos sensíveis e
   symlinks que escapem da allowlist. O identificador público será derivado do
   caminho real e a abertura usará o identificador, não um caminho arbitrário.
6. Claude Code será iniciado como CLI interativo no workspace validado por uma
   ferramenta própria. Distribuição, terminal e executável serão descobertos ou
   configuráveis. A bridge impedirá aberturas duplicadas em uma janela curta.
7. Os 16 agentes continuam como identidades compatíveis. O orquestrador deve
   preferir roteamento direcionado/capability-based e squads efêmeros. Remoção ou
   conversão de identidade exige testes de equivalência posteriores.
8. O adapter Obsidian existente será classificado como base interna. Um vault
   externo somente será conectado após descoberta explícita, inicialmente em
   modo somente leitura.
9. Atalhos pessoais serão dados estruturados (`url` ou aplicação allowlisted),
   nunca aliases de shell. Criação, execução e remoção exigem confirmação e
   auditoria.
10. O host agent será um serviço `systemd --user` com PATH controlado, construído
    sem carregar arquivos de inicialização do shell ou credenciais não
    relacionadas à automação nativa.

## Componentes

```text
Cockpit React
  ├─ Card registry ── consultas independentes ── APIs existentes
  ├─ Command field ── transcrição revisável ── intent parser
  └─ Projetos locais ── id opaco ── API local-projects
                                      │
FastAPI/RBAC/auditoria                │
  ├─ ProjectCatalog ── allowlist + metadados limitados
  ├─ ToolShortcutCatalog ── URL/app allowlisted + confirmação
  ├─ ExternalObsidian ── consulta read-only limitada
  └─ OperationalTools ── Host Agent ── WSL ── Claude Code
```

## Segurança

- raízes autorizadas configuradas, resolvidas com `Path.resolve()`;
- rejeição de traversal, symlink externo e projeto ambíguo;
- nenhuma leitura automática de `.env`, credenciais, chaves ou caches;
- subprocessos com argv ou script temporário gerado pelo servidor, sem texto de
  voz interpolado;
- confirmação explícita para lançamento de aplicação;
- auditoria com identificador/nome do projeto, nunca tokens ou conteúdo;
- timeout e limite de quantidade/profundidade para descoberta.

## Consequências

- A modernização pode ser liberada por partes e revertida restaurando a rota e
  removendo os novos endpoints/configurações.
- A configuração inicial de destaque é provisória enquanto o usuário não define
  a ordem final dos quatro cards principais.
- Corp precisa ser adicionada explicitamente às raízes autorizadas.
- Morning Jest e vault Obsidian externo permanecerão estados vazios acionáveis
  até existirem fontes reais.

## Rollback

1. Restaurar `/cockpit` como rota do HUD e `/` como Dashboard.
2. Remover a rota `local-projects` e a ferramenta de workspace.
3. Restaurar `DESKTOP_ALLOWED_ROOTS` anterior.
4. Fazer downgrade de `20260714_190000` para remover somente a tabela nova de
   atalhos; nenhuma coluna existente é alterada.
