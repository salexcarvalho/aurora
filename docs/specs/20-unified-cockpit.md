# Spec 20 — Cockpit unificado, voz revisável e projetos locais

## Escopo

O Cockpit é a página inicial e contém seis cards: Tarefas, Briefing, Agenda,
E-mails, Notícias e Morning Jest. Quatro podem ser destacados e a preferência é
armazenada localmente sem alterar o backend.

## Contrato de cards

```ts
type CockpitCardId =
  | "tasks" | "briefing" | "calendar"
  | "emails" | "news" | "morning-jest";

interface CockpitCardDefinition {
  id: CockpitCardId;
  title: string;
  route: string | null;
  defaultHighlighted: boolean;
  defaultOrder: number;
}
```

Cada card deve renderizar `loading`, `empty`, `error` e `ready` sem depender do
resultado dos demais. Morning Jest usa `unconfigured` enquanto nenhuma fonte
real estiver disponível.

## Campo de comando

Estados: `idle`, `listening`, `review`, `executing`, `error`. Texto digitado ou
transcrito é editável. Ações com efeito colateral só são executadas após envio
explícito. Cancelar interrompe escuta/fala e descarta a transcrição pendente.

Intenções locais cobertas sem LLM: navegar, atualizar card, criar/concluir
tarefa, alterar prioridade, resumir projeto, abrir workspace e cadastrar/abrir
atalho pessoal. Tarefa e atalho exigem uma segunda confirmação quando houver
mutação ou abertura externa. Nenhuma intenção aceita comando shell.

## Projetos locais

`GET /api/local-projects` retorna metadados limitados de projetos localizados
nas raízes configuradas. O backend nunca aceita um path de lançamento vindo do
frontend; `POST /api/local-projects/{id}/open-claude` resolve o ID no catálogo,
revalida a raiz e aciona a ferramenta auditada.

Metadados permitidos: ID opaco, nome, raiz, caminho relativo, tipo, branch,
última modificação, tecnologias e documentação principal. Conteúdo de código,
`.env`, chaves e credenciais não fazem parte desse contrato.

`GET /api/local-projects/{id}/summary` lê sob demanda somente documentação
conhecida, remove blocos de código/HTML e limita a resposta. Sem documentação,
o resumo é produzido exclusivamente com metadados já permitidos.

## Ferramentas pessoais

Atalhos cadastrados pelo usuário são persistidos em `user_tool_shortcuts` e
podem ser apenas URL HTTP(S) sem credenciais/query sensível ou aplicação de uma
allowlist. O frontend nunca envia argv, shell ou caminho de executável. Criar,
abrir e remover são auditados sem registrar o alvo integral.

## Claude Code

“Cloud Code” e “Claude Code” referem-se ao CLI `claude`. O executável deve ser
descoberto no host WSL; terminal e distribuição devem ser descobertos ou
configurados. A abertura usa modo interativo no diretório validado e evita
duplicidade acidental.

O host agent roda supervisionado por `systemd --user`. Seu runner monta um PATH
controlado com diretórios conhecidos do WSL, Windows, NVM e VS Code remoto; ele
não importa o ambiente do shell nem segredos de IA/banco/autenticação web.

## Obsidian externo

O vault gerenciado em `storage/obsidian` permanece separado. Um vault pessoal
opcional usa adapter read-only: não é criado, não segue symlinks, não retorna
caminho absoluto e limita quantidade/tamanho de notas. A busca só é ativada com
`OBSIDIAN_EXTERNAL_VAULT_DIR` explícito.

## Fora de escopo desta fase

- remoção física dos 16 agentes;
- escrita em vault Obsidian externo;
- comandos shell livres;
- conteúdo artificial para Morning Jest;
- envio ou mutação de e-mails/calendários.
