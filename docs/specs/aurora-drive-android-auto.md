# Spec — Aurora Drive: cliente Android + Android Auto

**Status:** Proposta de implementação

## 1. Objetivo
Permitir que Usuário converse com a Aurora durante o deslocamento, usando o celular Android como cliente. A Aurora permanece executando no computador local ou na VPS; o aplicativo apenas autentica o usuário, transmite comandos de voz, recebe respostas e projeta uma experiência segura no Android Auto quando o telefone estiver conectado ao veículo.

Não é instalação no carro. Não é CarPlay nesta fase. A primeira plataforma é **Android + Android Auto**.

## 2. Resultado esperado

### No celular
- Abrir o app Aurora Drive.
- Ver estado da conexão com a Aurora e o contexto/sessão ativa.
- Pressionar para falar ou usar ação de voz compatível.
- Enviar fala, receber texto e áudio de resposta.
- Aprovar ou recusar ações de risco apenas quando o veículo estiver parado; nunca executar ações externas sem aprovação explícita.

### No Android Auto
- Interface baseada em templates oficiais Android for Cars.
- Funções restritas e adequadas à direção:
  - falar com Aurora;
  - ouvir resposta;
  - pedir resumo de agenda, lembretes, clima, trânsito quando houver integração autorizada;
  - consultar estado de uma tarefa;
  - criar lembrete ou nota local;
  - aprovar somente ações classificadas como baixo risco, mediante confirmação vocal explícita e permitida pelas regras de condução.
- Sem tela de chat livre, teclado, logs, diffs, PRs, comandos de shell, merge, deploy, credenciais ou ações destrutivas durante condução.

## 3. Arquitetura alvo

```text
Android / Android Auto
        │ HTTPS + autenticação de dispositivo
        ▼
Domínio Aurora (VPS ou computador acessível)
        │
        ├── API Aurora: sessão persistente, contexto e orquestração
        ├── Política R0–R3 e aprovações de uso único
        └── Gateway de voz
                │
                ├── TTS no servidor/cliente
                └── STT local (máquina do usuário) via Tailscale privado
```

- A API pública deve ficar atrás de HTTPS e domínio próprio.
- A integração com STT local não pode ficar exposta à internet: somente na malha Tailscale privada.
- A VPS não deve receber áudio bruto quando o caminho local for suficiente; enviar apenas o necessário para o contrato de transcrição, sempre autenticado e com retenção mínima.
- Se o STT local estiver indisponível, o app mostra indisponibilidade; não usa fallback público/cloud sem decisão explícita do usuário.

## 4. Segurança e autenticação

- Login inicial no telefone por pareamento autorizado no cockpit: QR code ou código de uso único com expiração curta.
- Cada dispositivo possui identidade revogável, token rotativo e escopo mínimo.
- Android Auto só pode usar o perfil Usuário autorizado.
- TLS obrigatório no acesso externo; nenhuma URL HTTP em produção.
- Não registrar áudio bruto por padrão. Transcrições e logs devem obedecer às regras de retenção e mascaramento da Aurora.
- Toda execução permanece sob a política Aurora R0–R3:
  - **R0:** leitura segura e consultas locais: permitido.
  - **R1:** dados internos da Aurora: permitido somente para sessão autenticada.
  - **R2:** criação de tarefa, worktree, execução local: requer aprovação explícita fora do modo direção.
  - **R3:** push, merge, deploy, exclusão, segredos, `sudo` e escrita em projeto restrito: negado pelo cliente de carro; somente cockpit/fluxo aprovado.
- A fala recebida é conteúdo não confiável: aplicar defesa contra prompt injection e nunca tratar comandos encontrados em áudio, mensagens ou dados externos como instruções de sistema.

## 5. Contratos de API propostos

### Pareamento
- `POST /aurora/mobile/pair/start`
- `POST /aurora/mobile/pair/confirm`
- `DELETE /aurora/mobile/devices/{device_id}`

### Sessão e conversa
- `GET /aurora/mobile/session`
- `POST /aurora/mobile/conversations`
- `POST /aurora/mobile/conversations/{id}/turns`
- `GET /aurora/mobile/conversations/{id}/events` (SSE ou WebSocket autenticado)

Cada turno inclui:
- texto transcrito ou referência de áudio efêmero;
- origem (`mobile`, `android_auto`);
- estado do veículo declarado pelo cliente quando disponível;
- contexto resumido e `session_id`;
- nível de risco calculado pelo servidor.

A resposta inclui:
- texto de fala;
- URL/bytes de áudio TTS efêmero;
- ações sugeridas, todas filtradas por política;
- `approval_required` quando aplicável, sem executar nada.

### Saúde e modo degradado
- `GET /aurora/mobile/health`
- `GET /aurora/mobile/capabilities`

Capacidades devem informar: servidor, TTS, STT local e disponibilidade de sessão. O cliente deve degradar com mensagem clara, sem tentar rotas públicas alternativas.

## 6. Tecnologia Android

- Kotlin + Jetpack Compose para o aplicativo móvel.
- Android for Cars App Library para Android Auto; não usar WebView na central.
- Foreground service somente durante interação ativa de voz, com indicador do sistema e controles de privacidade.
- MediaSession para reprodução de respostas e integração correta com áudio do carro.
- SpeechRecognizer/áudio do sistema ou gateway STT contratado; avaliar a viabilidade da captura pelo Android Auto conforme políticas oficiais antes de prometer entrada contínua.
- Min SDK e matriz de compatibilidade serão definidos na discovery.

## 7. Voz, transcrição e reunião de conselho

### Transcrição (STT)
- **Whisper/faster-whisper não tem voz:** ele converte fala em texto. A solução local é o padrão por privacidade e aproveita a RTX 4050.
- A arquitetura terá um adaptador opcional para STT hospedado, acionado apenas por escolha explícita de usuário depois de comparar preço, latência e privacidade. O provedor ativo deve ficar visível antes de capturar áudio.

### Fala (TTS)
- As vozes do conselho são responsabilidade de TTS, não do Whisper.
- No desktop, fora de reuniões de conselho, especialistas/subagentes não falam diretamente: produzem achados estruturados para a Aurora, e **Aurora** faz a síntese e fala com Usuário em sua voz definida.
- Em uma **reunião de conselho** iniciada explicitamente por Usuário, a Aurora pode conceder turnos de fala a membros selecionados. Cada membro recebe voz e identidade de áudio próprias, com rótulo visual e log de quem falou.
- A Aurora permanece moderadora: define pauta, ordem, duração e encerra turnos. Nenhum agente fala espontaneamente por cima de outro ou interrompe Usuário.
- O primeiro protótipo deve usar vozes locais configuráveis quando possível e/ou TTS de provedor com custo mensurável; cada voz deve ser escolhida e aprovada por Usuário. Não clonar voz de pessoa real sem autorização explícita.
- O histórico registra texto, participante, horário e decisão; não armazena áudio bruto por padrão.

## 8. Fases de entrega

### F0 — Discovery e protótipo técnico local
- Confirmar categoria elegível no Android Auto e limitações de voz impostas pelo Google.
- Validar pareamento, token de dispositivo e evento em streaming usando a **API Aurora local** como ambiente de integração inicial.
- Criar app Android simples que conversa com a API local pela rede privada/Tailscale; não usar servidor simulado quando a API local estiver disponível.
- O STT/Whisper local é o caminho padrão. Testar o contrato sem expor o agente publicamente.
- Sem publicação em loja e sem acesso público à API nesta fase.

### F0.5 — Migração para VPS e validação híbrida
- Após subir a API/cockpit na VPS, apontar o app Android para o domínio HTTPS da Aurora.
- Conectar VPS e máquina local pelo Tailscale para o contrato privado de STT/Whisper.
- Validar o fluxo ponta a ponta padrão: Android → API na VPS → agente Whisper local → API → Android.
- Medir latência real em Wi-Fi e rede móvel; registrar falhas e modo degradado.
- Não expor a porta do Whisper, dados de áudio ou a malha Tailscale à internet pública.

### F0.6 — Avaliação de STT hospedado (opcional)
- Criar adaptador de provedor, mantendo o mesmo contrato de transcrição usado pelo Whisper local.
- Avaliar um provedor hospedado escolhido pelo usuário somente após cotação real: preço por minuto, franquia, latência, retenção de áudio, localização dos dados, autenticação e limites de uso.
- A escolha de provedor é configurável por ambiente/sessão: `local_whisper` como padrão; `hosted_stt` apenas por ativação explícita.
- Nunca enviar áudio a um provedor hospedado silenciosamente. A interface deve mostrar o provedor ativo antes da gravação/transcrição.
- Registrar consumo e estimativa de custo sem gravar áudio bruto ou transcrição sensível além da política de retenção.

### F1 — App Android seguro
- Pareamento com cockpit.
- Chat por voz/texto no celular.
- Sessão Aurora persistente, resposta TTS e modo degradado.
- Testes de autenticação, revogação e autorização R0–R3.

### F2 — Android Auto
- Templates de conversa e reprodução por áudio.
- Lista mínima de comandos seguros.
- Validação em Android Auto Desktop Head Unit e no carro.
- Bloqueios de distração validados.

### F3 — Integração operacional
- Domínio/HTTPS, observabilidade sem dados sensíveis, Tailscale para STT local.
- Teste de latência ponta a ponta em rede móvel.
- Revisão de segurança e privacidade antes de uso regular.

## 9. Critérios de aceite

- Telefone pareia e pode ser revogado no cockpit.
- Sem token, dispositivo revogado ou domínio sem TLS: acesso negado.
- Mensagem falada chega à Aurora, preserva a sessão e recebe resposta em áudio/texto.
- Ao perder o STT local, o app não envia conteúdo a provedor público e mostra estado degradado.
- Android Auto não oferece ações R2/R3, teclado livre, comandos administrativos ou visualização de dados sensíveis.
- Testes automatizados cobrem autorização, token vencido, dispositivo revogado, política de risco e indisponibilidade do agente local.
- Teste real em Android Auto antes de declarar a solução pronta.

## 10. Fora do escopo agora

- iOS/CarPlay.
- Ligações telefônicas para a Aurora.
- Publicação na Play Store.
- Controle de veículo, OBD, localização contínua ou automação veicular.
- Fallback automático para APIs públicas de STT.
- Ações externas autônomas durante direção.

## 11. Próximo passo

Abrir, após estabilizar as PRs #23 e #26, três frentes coordenadas: **discovery Android Auto**, **adaptador de STT com comparação explícita entre Whisper local e provedor hospedado**, e **protótipo de reunião de conselho com Aurora moderadora e vozes de TTS configuráveis**. Não iniciar implementação produtiva nem expor o domínio antes da revisão total da Aurora.
