# UI Concept — Sala de Comando Aurora

## Visual

A interface deve parecer uma sala de comando futurista.

## Tela inicial

```txt
┌───────────────────────────────────────────────┐
│ Aurora COMMAND CENTER                         │
│ Olá Usuário, pronto para iniciar o briefing?   │
│                                               │
│ [Iniciar Conselho Diário]                │
│ [Revisar Projetos] [Tarefas] [Vendas]         │
│ [Renovações] [Prompt para Codex]              │
└───────────────────────────────────────────────┘
```

## Cores sugeridas

| Agente | Cor |
|---|---|
| Aurora | Azul neon |
| Bússola | Preto/cinza |
| Atlas | Azul/vermelho |
| Pilar | Vermelho/dourado |
| Crivo | Verde |
| Farol | Preto/vermelho |
| Eco | Vermelho/azul |
| Cume | Roxo |
| Alicerce | Azul elétrico |
| Sentinela | Preto/violeta |
| Vigia | Laranja/místico |
| Acervo | Verde/amarelo |
| Lume | Roxo tecnológico |
| Sonda | Marrom/laranja |
| Órbita | Cinza/vermelho |
| Engrenagem | Vermelho/preto |

## Componentes

### AgentCard

Campos:

```txt
nome
avatar/ícone
cor
status
função
resumo
ações sugeridas
botão detalhar
botão criar tarefa
```

### Timeline

Deve mostrar:

```txt
Aurora iniciou
Bússola respondeu
Atlas respondeu
Pilar respondeu
...
Aurora consolidou
```

### Command Input

Campo fixo:

```txt
"Fale com o Aurora..."
```

Exemplos de comandos:

```txt
Olá Aurora, o que temos hoje?
Revisar InfraVision
Gerar prompt para Codex
Criar tarefas para ARS Digital
Ver vendas e renovações
```

## Animação

Usar Framer Motion para:

- entrada dos cards;
- sequência do briefing;
- status pulsando;
- timeline progressiva.

## Estados

```txt
idle
running
agent-speaking
waiting-confirmation
completed
error
```
