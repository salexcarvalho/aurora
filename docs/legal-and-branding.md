# Direitos autorais, marca e estratégia de nome

Data da revisão: 2026-07-13. Este documento é uma análise técnica de risco, não um parecer jurídico.

## Diagnóstico

O código-fonte, textos, prompts e elementos visuais originais do projeto podem constituir material protegido. No Brasil, programas de computador têm regime próprio na [Lei nº 9.609/1998](https://www.planalto.gov.br/ccivil_03/leis/l9609.htm), complementado pela [Lei nº 9.610/1998](https://www.planalto.gov.br/ccivil_03/leis/l9610.htm). A proteção recai sobre a expressão criada — como o código — e não concede exclusividade abstrata sobre ideias, métodos ou o conceito de um assistente com agentes.

Isso não significa que todo o repositório pertença automaticamente a uma única pessoa. Antes de uma exploração comercial, é necessário confirmar:

- quem criou cada parte e sob qual vínculo contratual ou de trabalho;
- se colaboradores cederam ou licenciaram direitos;
- se trechos vieram de outros projetos e sob qual licença;
- quais partes tiveram assistência de IA e qual contribuição humana criativa e revisional foi feita;
- se modelos, fontes, ícones, prompts e dados permitem o uso pretendido.

O INPI informa que o registro de programa de computador não é obrigatório, mas aumenta a segurança para demonstrar autoria ou titularidade. O procedimento usa resumo `hash` do código e documentação assinada; consulte o [Guia Básico do INPI](https://www.gov.br/inpi/pt-br/servicos/programas-de-computador/guia-basico) e as [perguntas frequentes de programas de computador](https://www.gov.br/inpi/pt-br/acesso-a-informacao/perguntas-frequentes/programas-de-computador).

## Nomes e personas da build pública

A [Lei nº 9.279/1996](https://www.planalto.gov.br/ccivil_03/leis/l9279.htm) estabelece o regime brasileiro de marcas, e o registro válido dá ao titular exclusividade de uso nos limites legais. O INPI recomenda busca prévia e informa que o registro de marca dura dez anos, renovável; veja as [perguntas frequentes de marcas](https://www.gov.br/inpi/pt-br/acesso-a-informacao/perguntas-frequentes/marcas).

Versões anteriores do projeto usavam nome de franquia e nomes de personagens conhecidos para os agentes, o que representa risco alto de marca, direitos autorais sobre caracterização, associação indevida e concorrência desleal. **A build pública usa apenas nomes originais**: o produto se chama **Aurora** e os 15 especialistas têm codinomes próprios, sem relação com personagens, obras ou marcas de terceiros. Nenhuma imagem, avatar ou ilustração de personagens é distribuída. A única referência remanescente é a frase descritiva “baseada no modelo Jarvis”, que indica a inspiração conceitual (um assistente orquestrador com especialistas) sem usar o nome como marca do produto; os identificadores técnicos internos que ainda contêm essa palavra (nome do banco, contêineres e volumes do compose, unidade systemd, variáveis `JARVIS_*`, cabeçalhos `X-Jarvis-*` e chaves de frontmatter `jarvis_id`/`jarvis_type`) são apenas infraestrutura local e não aparecem na interface.

| Agente (id) | Codinome | Área |
| --- | --- | --- |
| `aurora` | Aurora | Orquestração |
| `bussola` | Bússola | Estratégia e prioridades |
| `atlas` | Atlas | Projetos e entregas |
| `pilar` | Pilar | Arquitetura de software |
| `crivo` | Crivo | Testes e qualidade |
| `farol` | Farol | Marketing |
| `eco` | Eco | Redes sociais |
| `cume` | Cume | Carreira e entregas |
| `alicerce` | Alicerce | Infraestrutura e DevOps |
| `sentinela` | Sentinela | Segurança |
| `vigia` | Vigia | Pesquisa e tendências |
| `acervo` | Acervo | Memória e documentação |
| `lume` | Lume | Inovação e experiência |
| `sonda` | Sonda | Diagnóstico e correção |
| `orbita` | Órbita | Comunicação e acompanhamento |
| `engrenagem` | Engrenagem | Pequenas automações |

“Aurora” também é um termo comum e ainda não passou por busca de anterioridade: antes de qualquer uso comercial, faça a busca descrita abaixo.

## Implementação de rebranding

O projeto possui dois perfis em `docs/reference/configs/brand-profiles.json`:

- `aurora` (padrão): marca Aurora com os codinomes acima;
- `neutral`: usa nomes puramente funcionais — Central, Estratégia, Projetos, Arquitetura, Qualidade etc.

Ative com `BRAND_PROFILE=neutral` (ou `aurora`), execute novamente o seed e reconstrua o frontend. Os IDs internos dos agentes são os mesmos nos dois perfis; só muda a apresentação.

“Personal Command Center” e “Central” são rótulos descritivos temporários, não nomes liberados para registro. Eles não passaram por busca de anterioridade.

## Escolha de um nome definitivo

Sugestões para brainstorming: **Aurenza**, **Nexora**, **Orbilume**, **Vetra**, **Lumora** e **Nexo Local**. Nenhuma está declarada disponível. Antes de escolher:

1. pesquisar o termo exato, radicais, grafias próximas e semelhança fonética na busca do INPI;
2. analisar as classes pertinentes ao software e aos serviços efetivamente oferecidos;
3. verificar domínio, lojas, redes sociais, razão social e uso não registrado relevante;
4. pesquisar também nos países onde haverá oferta;
5. submeter o nome e o logotipo a profissional de propriedade intelectual.

O material do INPI recomenda pesquisa por radical para encontrar semelhanças e análise da classe do produto/serviço; veja as [etapas para pedido de registro de marca](https://www.gov.br/inpi/pt-br/plataforma-integrada-de-atendimento/arquivos/documentos/etapas-para-pedido-de-registro-de-marca.pdf/%40%40download/file).

## Gate obrigatório antes de publicar

- `BRAND_PROFILE` definido no backend e no build do frontend (`aurora` ou `neutral`);
- zero referências legadas no artefato efetivamente distribuído, incluindo código-fonte quando ele fizer parte da distribuição;
- nome definitivo pesquisado e aprovado;
- cadeia de titularidade dos colaboradores documentada;
- `LICENSE` (MIT), `NOTICE` e avisos de terceiros revisados por advogado;
- uso do serviço de voz online da Microsoft (edge-tts) aceito para o texto falado;
- inventário/SBOM e licenças transitivas gerados para a versão exata;
- política de privacidade e termos dos provedores avaliados conforme o modo de uso.

## Vozes comunitárias e clones

Catálogos de voz de navegação, páginas públicas de clonagem e o rótulo “uso
comercial” de uma plataforma não demonstram, isoladamente, autorização do
titular da gravação, da interpretação, da voz ou do personagem. O projeto não
deve incorporar uma voz apenas porque ela está publicamente acessível ou foi
gerada por IA.

Em 2026-07-19 foram rejeitados para importação automática os pacotes de voz de personagem
fictício do catálogo `pipeeeeees/waze-voicepack-links` e um modelo público de voz
de personagem fictício do Fish Audio. No primeiro caso, a licença GPL-3.0 cobre o código do
catálogo, mas não há licença individual verificável para cada áudio externo. No
segundo, a própria página identifica o ativo como “Modelo Clone”, sem apresentar
prova pública de autorização do titular da identidade vocal. A avaliação técnica
completa está em `docs/reference/external-voice-and-local-ai-evaluation.md`.
