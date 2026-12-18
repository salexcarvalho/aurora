# ADR 0017 — Identidade sonora original e ativação por palmas

**Status:** Aceito  
**Data:** 2026-07-19

## Contexto

A Central precisava ter uma assinatura vocal coerente, sofisticada e
reconhecível, além de uma forma opcional de ativação sem toque. O projeto não
pode depender de gravações, trilhas, efeitos ou vozes protegidas, nem clonar a
voz de atores ou terceiros sem autorização. Um detector permanentemente ligado
também criaria risco de privacidade, realimentação com o TTS e falsos positivos.

## Decisão

Adotar uma identidade sonora original composta por:

- perfil de fala base em português brasileiro, masculino, grave, controlado e
  levemente mais lento;
- seleção preferencial de vozes naturais/neural pt-BR no navegador;
- um único perfil vocal para a Central, inclusive ao assumir especializações;
- sinais curtos de ativação, resposta, espera e erro sintetizados localmente com
  osciladores Web Audio, sem amostras ou arquivos de terceiros;
- ativação opcional por **duas palmas**, processada inteiramente no navegador;
- detector de transientes com piso de ruído adaptativo, liberação obrigatória
  entre palmas, janela temporal e cooldown;
- ciclo de vida exclusivo: quando o opt-in já foi concedido, o detector pode
  armar inclusive na tela de boot; durante STT/TTS ele é suspenso e seu stream
  é encerrado;
- ordem de ativação estrita: assinatura sonora, saudação e somente então STT,
  evitando que o reconhecimento capture o próprio sistema.

A ativação por palmas permanece desligada por padrão. A análise usa apenas pico
e energia RMS do frame corrente. Não usa `MediaRecorder`, não transcreve, não
envia e não persiste áudio.

Modelos Piper são fornecidos pelo operador e só podem ser usados quando sua
licença for compatível. É proibido cadastrar clones não autorizados de atores,
personagens ou terceiros.

## Consequências

- A assinatura sonora é original e pode evoluir sem depender de propriedade
  intelectual de produções existentes.
- A qualidade final da voz depende do modelo Piper licenciado instalado ou das
  vozes oferecidas pelo sistema operacional.
- O usuário precisa conceder permissão de microfone e pode desativar palmas e
  sinais sonoros separadamente.
- A exclusão mútua entre detector, STT e TTS reduz loops acústicos e uso
  simultâneo do microfone.
- Ambientes ruidosos podem exigir ajuste de sensibilidade; o botão de voz
  permanece como alternativa completa e acessível.
- Ao habilitar palmas pelo HUD com STT ativo, o canal normal entra em espera;
  duas palmas o reativam sem manter dois capturadores concorrentes.
