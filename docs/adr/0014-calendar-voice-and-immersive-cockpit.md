# ADR 0014 — Microsoft Calendar, STT local e Cockpit imersivo operacional

**Status:** Aceito
**Data:** 2026-07-14

## Contexto

O contrato normalizado de agenda já comporta múltiplos provedores, mas o OAuth e
o sincronizador limitam calendário ao Google. O reconhecimento de voz depende do
serviço Web Speech do navegador. No modo imersivo, três colunas fixas e um campo
de comando com altura mínima grande deixam os cards do Cockpit fora do fluxo
principal e criam espaço vertical ocioso.

## Decisão

1. Microsoft Calendar será somente leitura via Microsoft Graph, usando
   `Calendars.Read`, autoridade `common`, PKCE e os tokens já protegidos pelo
   cofre de integrações. Eventos serão convertidos para `CalendarRecord` e
   persistidos no modelo existente.
2. O STT preferencial será local e progressivo: o navegador captura blocos
   curtos com `MediaRecorder`, envia áudio autenticado ao FastAPI e recebe texto
   parcial. O backend usa `faster-whisper` opcional, limites de tamanho,
   concorrência e tempo; áudio nunca é persistido. Web Speech continua como
   fallback.
3. O modo imersivo passa a rolar normalmente. Comando e canal ativo ocupam a
   primeira faixa; os seis cards operacionais do Cockpit ocupam uma grade
   responsiva abaixo; telemetria e dock de agentes permanecem compactos.
4. Dependências Python serão auditadas por lock. A CI produzirá SBOM CycloneDX
   separado para núcleo e extras, evitando misturar perfis que não são
   instalados juntos.
5. A ativação e o campo de voz compartilharão um núcleo visual reativo. O
   componente representa estados reais (`idle`, `listening`, `thinking` e
   `speaking`) com arcos, pulso e equalização distintos; o núcleo é também o
   controle primário de ligar/pausar a voz. O núcleo mantém rotação contínua;
   durante a escuta, o equalizador usa frequências reais do microfone obtidas
   com `AnalyserNode`, sem gravar ou transmitir dados adicionais.
6. O campo imersivo usa fundo azul liso com gradientes discretos. Malha
   quadriculada e círculos decorativos grandes não fazem parte dessa tela.

## Segurança e privacidade

- menor escopo Microsoft compatível com os dados exibidos;
- IDs de calendário são escapados antes de compor URLs;
- upload STT autenticado, tipos MIME allowlisted e tamanho limitado durante a
  leitura; arquivo temporário apagado em `finally`;
- texto transcrito continua passando pelo parser de intenções e nunca vira
  shell;
- áudio, tokens e conteúdo de eventos não entram em logs de erro;
- STT e suas dependências ficam desabilitados quando o extra não está instalado.
- a camada visual não captura áudio nem cria um segundo fluxo de estado; ela
  apenas analisa em memória um `MediaStream` autorizado e projeta o estado do
  hook de voz existente. No STT local, o stream de captura é reaproveitado.

## Consequências e rollback

Não há alteração de schema. Reverter consiste em retirar `calendar` das
capacidades Microsoft, desabilitar `LOCAL_STT_ENABLED` e restaurar a composição
anterior de `Hud.tsx`. As contas e eventos existentes continuam válidos.
