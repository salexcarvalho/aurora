# ADR 0016 — Camada visual premium e modo FACE

**Status:** Aceito  
**Data:** 2026-07-19

## Contexto

O Cockpit e o modo imersivo já continham os fluxos operacionais necessários,
mas a hierarquia dos cards, o acabamento visual e a percepção de atividade do
núcleo de voz não comunicavam um command center avançado. Uma reescrita da
aplicação ou do design system aumentaria o risco de regressão sem melhorar os
contratos funcionais.

## Decisão

Adicionar uma camada visual progressiva carregada por último, identificada por
`design-layer`, que:

- centraliza tokens de cor, espaçamento, raio, profundidade e movimento;
- organiza o Cockpit em grade bento, preservando a ordenação configurável;
- aplica superfícies de vidro, contraste e estados de foco consistentes;
- torna o núcleo FACE reativo aos estados de voz, com órbitas e frequências;
- remove o quadriculado dominante do fundo, mantendo azul-marinho com luz
  ambiente discreta;
- expõe FACE por navegação, tecla `F` e query string `?face=1`; `Esc` retorna ao
  Cockpit;
- respeita `prefers-reduced-motion` e usa transformações/opacidade nas animações.

O CSS permanece em `frontend/public/design-layer.css`. O bootstrap React move o
link para a última posição entre as folhas de estilo após o Vite montar seus
assets, garantindo a cascata também no build de produção.

## Consequências

- Nenhum endpoint, modelo de dados ou fluxo de negócio é alterado.
- O design pode ser ajustado por tokens sem reescrever componentes.
- O arquivo original de entrada foi preservado como backup anterior à camada.
- Animações são desativadas ou reduzidas conforme a preferência do sistema.
- Testes dedicados protegem os atalhos globais e seu bloqueio durante digitação.

