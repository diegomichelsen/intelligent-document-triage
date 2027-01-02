# Arquitetura

[← Voltar ao README](../README.md)

## Visão geral

```mermaid
flowchart LR
    subgraph Canais["Entrada (webhooks do n8n)"]
        D[Google Drive<br/>arquivo criado]
        E[E-mail<br/>anexos]
        R[ERP<br/>documento criado]
    end
    D & E & R --> N[1. Normalização<br/>+ idempotência SHA-256]
    N -->|já visto| DUP[Ignorar duplicado]
    N --> X[2. Extração<br/>PDF ou OCR]
    X --> C[3. Agente classificador<br/>RAG: tipos + regras]
    C --> V[4. Validações<br/>e confiança por campo]
    V -->|confiança ≥ 80%<br/>e regras ok| A[5a. Arquivar<br/>renomear + mover + índice]
    V -->|senão| H[5b. Fila de revisão humana]
    H -->|aprovar / corrigir| A
    A & H & DUP --> AU[6. Auditoria<br/>log JSON, métricas]
    AU --> M[Monitor 30 min<br/>alertas Slack]
    AU --> P[Painel / simulador]
```

| Camada | O que faz | Onde |
|---|---|---|
| Orquestração | 3 workflows importados e publicados no `docker compose up`: ponta a ponta (3 webhooks + lote manual), revisão humana (webhook) e monitor (a cada 30 min + webhook) | `n8n/workflows/` (gerados por `scripts/gerar_workflows.py`) |
| Ingestão | Normaliza os formatos dos 3 canais, baixa o arquivo (URL, base64 ou storage da demo), SHA-256 como chave de idempotência | `src/ingestao.py` |
| Extração | Texto nativo do PDF (pypdf); OCR com Tesseract para imagens e PDFs escaneados, com confiança média por palavra | `src/extracao.py` |
| Agente + RAG | BM25 sobre a base de tipos e regras da empresa; Claude com saída estruturada ou classificador simulado determinístico | `src/rag.py`, `src/classificador.py`, `data/base_conhecimento/` |
| Regras | CNPJ/CPF (dígito verificador), datas, vigência, soma dos itens, campos obrigatórios, alçada, LGPD; confiança por campo e decisão | `src/validacao.py` |
| Entrega | Renomeia `data_tipo_parte_numero`, move para a pasta do tipo (pessoal → pasta restrita), atualiza `indice.json`, Excel | `src/arquivamento.py`, `src/triagem.py` |
| Observabilidade | Trilha de eventos no SQLite, log estruturado `auditoria.jsonl`, métricas, alertas de falha e de documento parado | `src/observabilidade.py`, `src/servico.py` |
| API | Um endpoint por etapa (o n8n chama nó a nó) + simulador e demo | `src/api/main.py` (Swagger em `/docs`) |
| Apresentação | Simulador/painel em HTML único: ao vivo com o n8n local, replay do `resultado.json` no GitHub Pages | `docs/index.html` |

## Estrutura do repositório

```
├── src/
│   ├── gerar_dados.py        # documentos fictícios (PDF e scans) + eventos dos 3 canais + gabarito
│   ├── ingestao.py           # 1. normalização dos canais + hash
│   ├── extracao.py           # 2. PDF ou OCR
│   ├── rag.py                # base de conhecimento (BM25)
│   ├── classificador.py      # 3. agente classificador (Claude ou simulado)
│   ├── validacao.py          # 4-5. validações, confiança e decisão
│   ├── arquivamento.py       # 6. nome padrão, pasta e índice
│   ├── observabilidade.py    # 7. log estruturado, alertas, Execucao
│   ├── servico.py            # uma função por etapa sobre o estado (SQLite)
│   ├── estado.py             # documentos, hashes, fila, eventos, alertas
│   ├── triagem.py            # execução em lote: Excel, resultado.json, painel
│   ├── llm.py                # cliente do Claude (saída estruturada)
│   └── api/main.py           # FastAPI: endpoints que o n8n chama + simulador
├── n8n/workflows/            # ponta a ponta · revisão humana · monitor
├── data/
│   ├── arquivos/             # 15 documentos fictícios (PDF e JPG escaneado)
│   ├── eventos/              # payloads de webhook: drive.json, email.json, erp.json
│   ├── base_conhecimento/    # tipos de documento e regras da empresa (RAG)
│   └── gabarito.json         # tipo e decisão esperados por documento
├── docs/                     # GitHub Pages: index.html (simulador) · resultado.json · demo.gif
├── scripts/                  # gerar_workflows.py · gravar_gif.py · gravar_gif.sh · notas_release.py
├── tests/test_triagem.py
├── docker-compose.yml · Dockerfile · .env.example
└── .github/workflows/        # testes.yml (push/PR) · triagem.yml (diária) · release.yml (versão nova)
```

## Qualidade e confiabilidade

- **33 testes** (pytest): CNPJ/CPF, soma dos itens, vigência, data futura, campo obrigatório, penalidade de confiança, cada regra de decisão, normalização dos 3 canais, eventos inválidos, replay idempotente, anexo base64, bloqueio de path traversal, PDF e OCR, RAG + classificador por tipo, tolerância a erros de OCR, nome padrão, **pipeline acertando 15/15 do gabarito**, LGPD (CPF mascarado), revisão humana (aprovar/corrigir/rejeitar), monitor sem alerta repetido, **API encadeada exatamente como o n8n chama** e **workflows do n8n apontando para rotas que existem**.
- **CI antes de tudo**: lint (ruff) + testes em todo push/PR; a execução diária só roda depois dos testes.
- **Testado com Docker**: `docker compose up` sobe API e n8n, importa e publica os 3 workflows; os 14 eventos disparados pelo simulador viram 14 execuções com sucesso no n8n e o lote manual roda no canvas com o mesmo resultado do Python.
- **Validação de entrada**: payload de webhook fora do contrato do canal é rejeitado (422) e logado.
- **Reprodutível**: dados gerados com seed fixa; modo simulado determinístico.
- **Sem credenciais no código**: tudo por variável de ambiente; `.env` fora do Git.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` usa o classificador simulado; falha do Claude cai para o simulado; sem Tesseract o escaneado vai para revisão; sem Slack o alerta é registrado como simulado; sem n8n o simulador processa direto na API.
