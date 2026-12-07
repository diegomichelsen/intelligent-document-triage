# 📄 Triagem inteligente de documentos

[![Triagem de documentos](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/triagem.yml/badge.svg)](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/triagem.yml)
[![Testes](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-30%20passando-brightgreen)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
![Licença](https://img.shields.io/badge/licença-MIT-blue)

**EN** · Intelligent document triage orchestrated by n8n: files arrive from Google Drive, e-mail attachments and an ERP webhook, get deduplicated by hash, read (PDF text or OCR), classified by a RAG-grounded agent (Claude or a deterministic simulated mode), validated field by field (CNPJ, CPF, dates, totals) and either auto-archived with a standard name or sent to a human review queue, with a full audit trail. Demo data is fictional.

**PT-BR** · Triagem inteligente de documentos orquestrada pelo n8n: os arquivos chegam pelo Google Drive, por anexos de e-mail e pelo ERP, são deduplicados por hash, lidos (texto do PDF ou OCR), classificados por um agente com RAG (Claude ou modo simulado), validados campo a campo e arquivados sozinhos com nome padrão ou enviados para revisão humana, com trilha de auditoria completa.

![Demonstração: o simulador dispara os webhooks, o n8n executa o fluxo ponta a ponta e o painel mostra o resultado](docs/demo.gif)

### 👉 [Abrir o simulador ao vivo](https://diegomichelsen.github.io/intelligent-document-triage/)

> **Dados 100% fictícios.** Empresas, CNPJs, CPF e valores foram inventados por `src/gerar_dados.py` (seed fixa). Veja [Do demo à produção](#do-demo-à-produção) para ligar nos sistemas reais.

## Sumário
- [O problema](#o-problema)
- [Resultados da demonstração](#resultados-da-demonstração)
- [Arquitetura](#arquitetura)
- [Regras de negócio](#regras-de-negócio)
- [Qualidade e confiabilidade](#qualidade-e-confiabilidade)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Rodando na sua máquina](#rodando-na-sua-máquina) · [ver o processo no n8n](#ver-o-processo-inteiro-no-n8n) · [regravar o GIF](#regravar-o-gif)
- [Configuração](#configuração)
- [Publicação](#publicação)
- [Do demo à produção](#do-demo-à-produção)
- [Roadmap](#roadmap)

## O problema

Notas fiscais, contratos, comprovantes e documentos pessoais chegam por canais diferentes (pasta do Drive, caixa de e-mail, ERP). Alguém precisa abrir um por um, descobrir o que é, conferir CNPJ, datas e valores, renomear, mover para a pasta certa e avisar quando algo está errado. É lento, sujeito a erro de digitação, arquivos se perdem ou são processados duas vezes, e documentos com dados pessoais ficam em pastas abertas.

Esta automação faz a triagem de ponta a ponta e deixa para a pessoa só o que precisa de julgamento: a fila de revisão, com o motivo de cada pendência.

## Resultados da demonstração

Última execução (`python -m src.triagem`, modo simulado, 14 eventos dos 3 canais):

| Indicador | Valor |
|---|---|
| Arquivos recebidos (Drive 5 · e-mail 6 · ERP 5) | **16** |
| Duplicados barrados por hash (reenvio por e-mail de uma NF já recebida pelo Drive) | **1** |
| Arquivados automaticamente | **10 de 15** (taxa de automação **67%**) |
| Enviados para revisão humana, com motivo | **5** (+1 que já estava na fila desde ontem) |
| Acerto contra o gabarito plantado (tipo e decisão) | **15/15** |
| Alertas | **1** (documento parado na fila além do SLA de 24 h) |
| Tempo de processamento | ~0,2 s por documento (OCR incluso), ~3 s o lote |

Casos plantados que vão para revisão: CNPJ com dígito verificador inválido, NF acima da alçada de R$ 50 mil, NF cuja soma dos itens não bate com o total, scan ilegível (OCR com baixa confiança) e uma ata de reunião (tipo fora da base).

## Arquitetura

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

## Regras de negócio

| Resultado | Quando acontece |
|---|---|
| **Arquivado automaticamente** | Tipo reconhecido, confiança do documento ≥ 80%, todas as validações ok e nenhuma regra da empresa pedindo conferência |
| **Revisão humana** | Confiança abaixo do limiar, validação reprovada (CNPJ/CPF inválido, soma ≠ total, data inválida ou futura, vigência ausente), NF acima da alçada, tipo desconhecido, leitura/OCR abaixo de 60% ou falha na extração |
| **Duplicado** | Mesmo conteúdo (SHA-256) já recebido por qualquer canal: registrado, auditado e não reprocessado (replay seguro de webhook) |
| **Pasta restrita** | Documento pessoal: arquivado em `restrito/`, CPF mascarado em log, índice e painel (LGPD) |
| **Alerta** | Falha de etapa ou documento na fila há mais que o SLA (24 h); enviado ao Slack ou registrado como simulado |

- **Confiança** = confiança do tipo × menor confiança entre os campos obrigatórios. A confiança do campo vem da leitura (99% no texto nativo do PDF, média do OCR no escaneado) e cai para 30% se o campo reprovar numa validação.
- **Nome padrão**: `AAAA-MM-DD_tipo_parte_numero.ext`, por exemplo `financeiro/notas-fiscais/2026/03/2026-03-05_nota_fiscal_nimbus-cloud-hosting_000123.pdf`.
- **Revisão**: aprovar arquiva com o nome padrão; corrigir permite trocar o tipo e campos (marcados como corrigidos, confiança 100%); rejeitar encerra. Tudo fica na trilha com o nome do revisor.

## Qualidade e confiabilidade

- **30 testes** (pytest): CNPJ/CPF, soma dos itens, vigência, data futura, campo obrigatório, penalidade de confiança, cada regra de decisão, normalização dos 3 canais, eventos inválidos, replay idempotente, anexo base64, bloqueio de path traversal, PDF e OCR, RAG + classificador por tipo, tolerância a erros de OCR, nome padrão, **pipeline acertando 15/15 do gabarito**, LGPD (CPF mascarado), revisão humana (aprovar/corrigir/rejeitar), monitor sem alerta repetido, **API encadeada exatamente como o n8n chama** e **workflows do n8n apontando para rotas que existem**.
- **CI antes de tudo**: lint (ruff) + testes em todo push/PR; a execução diária só roda depois dos testes.
- **Testado com Docker**: `docker compose up` sobe API e n8n, importa e publica os 3 workflows; os 14 eventos disparados pelo simulador viram 14 execuções com sucesso no n8n e o lote manual roda no canvas com o mesmo resultado do Python.
- **Validação de entrada**: payload de webhook fora do contrato do canal é rejeitado (422) e logado.
- **Reprodutível**: dados gerados com seed fixa; modo simulado determinístico.
- **Sem credenciais no código**: tudo por variável de ambiente; `.env` fora do Git.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` usa o classificador simulado; falha do Claude cai para o simulado; sem Tesseract o escaneado vai para revisão; sem Slack o alerta é registrado como simulado; sem n8n o simulador processa direto na API.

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
├── scripts/                  # gerar_workflows.py · gravar_gif.py · gravar_gif.sh
├── tests/test_triagem.py
├── docker-compose.yml · Dockerfile · .env.example
└── .github/workflows/        # testes.yml (push/PR) · triagem.yml (diária)
```

## Rodando na sua máquina

**Com Docker (API + n8n, o jeito de ver tudo funcionando):**

```bash
git clone https://github.com/diegomichelsen/intelligent-document-triage.git
cd intelligent-document-triage
docker compose up --build
```

- Simulador: http://localhost:8000 → **▶ Executar**
- n8n: http://localhost:5678 (no primeiro acesso o n8n pede para criar o usuário dono, é local)
- API (Swagger): http://localhost:8000/docs

### Ver o processo inteiro no n8n

1. **Pelo simulador**: clique em **▶ Executar** em http://localhost:8000. Ele envia os 14 eventos de demo para os webhooks reais do n8n (`/webhook/drive`, `/webhook/email`, `/webhook/erp`) e o painel acompanha cada documento ao vivo. Clique em **Abrir execuções no n8n** e veja uma execução por evento, com o caminho percorrido nó a nó (clique num nó para ver entrada e saída).
2. **Direto no canvas**: abra o workflow **Triagem de documentos · ponta a ponta** e clique em **Execute workflow** (gatilho *Executar lote de demonstração*). O lote inteiro roda ao vivo no canvas, com a contagem de itens em cada ramo: 10 arquivados, 5 na revisão, 1 duplicado.
3. **Revisão humana**: na fila do simulador, **Aprovar** ou **Rejeitar** dispara o workflow *revisão humana* no n8n.

> Cada etapa tem uma pausa de 0,7 s (`DEMO_ATRASO_MS`) só para dar tempo de acompanhar. Use `DEMO_ATRASO_MS=0 docker compose up` para velocidade real.

### Regravar o GIF

```bash
bash scripts/gravar_gif.sh          # sobe a stack, espera ficar pronta e grava docs/demo.gif
```

O roteiro (`scripts/gravar_gif.py`, Playwright + ffmpeg): simulador disparando os webhooks → aba *Executions* do n8n → lote executando ao vivo no canvas → resultado no painel. Se você já criou o usuário dono do n8n, informe o login: `N8N_EMAIL=voce@exemplo.com N8N_SENHA=... bash scripts/gravar_gif.sh`. Num n8n novo o script cria o dono `demo@triagem.exemplo` / `Triagem#2026` (só na sua máquina).

**Sem Docker (só Python):**

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt                         # OCR: instale também o tesseract-ocr (+ por)
python -m src.gerar_dados                               # opcional: os dados já estão no repositório
python -m src.triagem                                   # processa o lote e atualiza docs/
pytest                                                  # 30 testes
uvicorn src.api.main:app --port 8000                    # simulador em http://localhost:8000 (sem n8n processa direto na API)
```

Abra `docs/index.html` com duplo clique para ver o painel offline (os dados estão embutidos no HTML).

## Configuração

| Variável | Para quê | Padrão |
|---|---|---|
| `ANTHROPIC_API_KEY` | Liga o agente classificador com Claude | vazio (modo simulado) |
| `MODELO_IA` / `ESFORCO_IA` | Modelo e esforço do Claude | `claude-opus-5-5` / `medium` |
| `MODO_IA` | `simulado` força o modo simulado | `auto` |
| `LIMIAR_CONFIANCA` | Confiança mínima para arquivar sozinho | `0.80` |
| `LIMITE_ALCADA_NF` | NF acima disso vai para conferência | `50000` |
| `SLA_REVISAO_HORAS` | Tempo máximo na fila antes do alerta | `24` |
| `RAG_TOP_K` | Trechos recuperados da base | `3` |
| `SLACK_WEBHOOK_URL` | Envio real dos alertas | vazio (simulado) |
| `DEMO_ATRASO_MS` | Pausa por etapa para acompanhar no n8n | `700` no Docker, `0` fora |
| `N8N_WEBHOOK_BASE` | Onde a API encontra os webhooks do n8n | `http://n8n:5678/webhook` no Docker |
| `PASTA_DADOS` / `PASTA_SAIDA` / `BANCO_TRIAGEM` | Caminhos de entrada, saída e banco | `data/`, `output/`, `output/triagem.db` |

## Publicação

1. **Settings → Pages**: *Deploy from a branch*, branch `main`, pasta `/docs`.
2. **Settings → Actions → General → Workflow permissions**: *Read and write permissions*.
3. **Actions → Triagem de documentos → Run workflow** (depois roda todo dia às 08:00 de Brasília).
4. Opcional: segredos `ANTHROPIC_API_KEY` e `SLACK_WEBHOOK_URL` em *Settings → Secrets and variables → Actions*.

## Do demo à produção

| Hoje (demo) | Em produção |
|---|---|
| Webhooks recebem payloads fictícios de `data/eventos/` | **Drive**: nó *Google Drive Trigger* (pasta de entrada) → `/webhook/drive`. **E-mail**: nó *IMAP Email* ou *Gmail Trigger* com anexos em base64 → `/webhook/email`. **ERP**: webhook de "documento criado" do ERP apontando para `/webhook/erp` |
| Arquivos servidos por `/arquivos` (storage fictício) | URL assinada do Drive/ERP ou anexo base64 (já suportados em `src/ingestao.py`) |
| "Arquivo" é a pasta `output/arquivo/` | Mover no Google Drive/SharePoint com o mesmo caminho relativo; índice em banco ou planilha |
| SQLite local | PostgreSQL (mesmo esquema de `src/estado.py`) |
| Classificador simulado | `ANTHROPIC_API_KEY` liga o Claude com saída estruturada, usando a mesma base de RAG |
| Alerta simulado | `SLACK_WEBHOOK_URL` (ou nó do Slack/Teams no workflow de monitor) |
| Fila de revisão no simulador | Formulário do n8n, Slack interativo ou ferramenta interna chamando `/webhook/revisao` |
| n8n local sem fila | n8n em servidor com modo *queue*, retentativas e workflow de erro |

## Roadmap

- [x] 3 canais por webhook com normalização e idempotência por hash
- [x] Extração de PDF e OCR com confiança
- [x] Agente classificador com RAG (Claude ou simulado) e campos por tipo
- [x] Validações (CNPJ, CPF, datas, somas) e confiança por campo
- [x] Arquivo automático × revisão humana, nome padrão e índice
- [x] Auditoria: log estruturado, métricas, alertas de falha e de documento parado
- [x] n8n com 3 workflows importados e publicados no Docker; simulador disparando os webhooks reais
- [ ] Conectores reais (Google Drive Trigger, IMAP, ERP) no lugar dos payloads de demo
- [ ] Embeddings no RAG para bases maiores
- [ ] Aprendizado com as correções da revisão (exemplos few-shot por tipo)
- [ ] PostgreSQL e n8n em modo fila

## Autor

**Diego Michelsen** · [github.com/diegomichelsen](https://github.com/diegomichelsen)
