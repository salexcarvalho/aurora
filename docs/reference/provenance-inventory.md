# Inventário de proveniência

Revisão: 2026-07-13.

| Origem | Uso no projeto | Situação |
|---|---|---|
| Código, testes, documentação e prompts deste repositório | Produto principal | Política privada em `LICENSE`; titularidade individual ainda deve ser confirmada por histórico e contratos. |
| Dependências Python e npm | Runtime/build/teste | Licenças diretas registradas em `THIRD_PARTY_NOTICES.md`; versões/hashes nos locks. |
| Lucide | Ícones genéricos da UI | ISC; não foram encontrados arquivos de imagem de personagens na implementação. |
| Google Fonts | JetBrains Mono e Orbitron carregadas pela UI | OFL-1.1; links e condição de redistribuição documentados. |
| `edge-tts` | TTS neural online | LGPL-3.0; usa o serviço de voz da Microsoft (texto falado sai da máquina). |
| Squads100 (`/home/user/Pessoal/Squads100/squads`) | Referência conceitual para manifests, checkpoints e gates | Nenhum arquivo, prompt ou agente foi importado. Conceitos foram reimplementados manualmente; a origem não contém licença/NOTICE identificável. Ver `results/2026-07-13-squads100-compatibility-audit.md`. |
| Nomes/personas do perfil legado | Apresentação local | Referências de terceiros; não são reivindicadas como propriedade do projeto. Remover da distribuição pública. |
| VS Code, WSL, Cloud Code e CLIs externas | Interoperabilidade | Produtos externos, não incorporados ao licenciamento do projeto. |
| OpenAI, OpenRouter, NVIDIA e Anthropic | Serviços/SDKs de IA | Termos do provedor e credenciais do usuário aplicam-se separadamente. |

## Pendências de cadeia de titularidade

1. identificar autores humanos e datas por histórico do Git;
2. registrar contratos/cessões/licenças de colaboradores;
3. manter evidência dos prompts e revisões humanas relevantes quando houver assistência de IA;
4. executar scanner de licenças/SBOM por release, não apenas uma vez;
5. guardar localmente os model cards e textos integrais de licenças na preparação de uma distribuição.
