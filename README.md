# 📄 Triagem inteligente de documentos

**Triagem de documentos com OCR e IA que arquiva sozinha o que é seguro e manda o resto para revisão, com o motivo.**

[![Triagem de documentos](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/triagem.yml/badge.svg)](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/triagem.yml)
[![Testes](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/intelligent-document-triage/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-33%20passando-brightgreen)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)
![Licença](https://img.shields.io/badge/licença-MIT-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-D97757?logo=claude&logoColor=white)
![RAG](https://img.shields.io/badge/RAG-0F766E)
![OCR Tesseract](https://img.shields.io/badge/OCR%20Tesseract-5C6BC0)
![Humano no circuito](https://img.shields.io/badge/Humano%20no%20circuito-5A4FCF)
![LGPD](https://img.shields.io/badge/LGPD-37474F)

👉 **[Demo ao vivo](https://diegomichelsen.github.io/intelligent-document-triage/)** · [Arquitetura](docs/arquitetura.md) · [Regras e resultados](docs/regras.md) · [Operação](docs/operacao.md)

![Demonstração: Simulador disparando os webhooks, n8n executando o fluxo e o painel com o resultado](docs/demo.gif)

> **EN** · Document triage orchestrated by n8n: multi-channel intake, hash deduplication, OCR, RAG-grounded classification, field-level validation and a human review queue with an audit trail. All demo data is fictional.

## 🔎 Problema

Notas fiscais, contratos e comprovantes chegam por canais diferentes. Alguém abre um por um, confere CNPJ, datas e valores, renomeia e move. É lento, gera duplicidade e expõe dados pessoais.

## 💡 Solução

- **Três canais, um fluxo:** Drive, e-mail e ERP, com duplicados barrados por hash.
- **Leitura de PDF e imagem:** texto nativo ou OCR, com confiança por campo.
- **Validação campo a campo:** CNPJ, CPF, datas, somas e alçada.
- **Revisão humana com motivo:** só o que precisa de julgamento chega à pessoa.
- **LGPD:** documento pessoal vai para pasta restrita, com CPF mascarado.

## 📊 Resultados

Lote fictício com 16 arquivos recebidos, no modo simulado:

| Indicador | Resultado |
|---|---|
| Arquivados automaticamente | **10 de 15** (67%) |
| Acerto contra o gabarito plantado | **15 de 15** |
| Duplicados barrados | **1** |
| Testes automatizados | **33** |

Tabela completa em [docs/regras.md](docs/regras.md).

## 🏗️ Arquitetura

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

Camadas, arquivos e decisões de qualidade em [docs/arquitetura.md](docs/arquitetura.md).

## 🚀 Como rodar

```bash
git clone https://github.com/diegomichelsen/intelligent-document-triage.git
cd intelligent-document-triage
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m src.triagem       # lote completo e painel
pytest                      # testes
```

O painel fica em `docs/index.html` e funciona offline. Para subir a API com o n8n, use `docker compose up --build`. Configuração e publicação em [docs/operacao.md](docs/operacao.md).

## 📚 Documentação

| Documento | Conteúdo |
|---|---|
| [Arquitetura](docs/arquitetura.md) | camadas, estrutura do repositório, qualidade e confiabilidade |
| [Regras e resultados](docs/regras.md) | regras de negócio, critérios e resultados completos |
| [Operação](docs/operacao.md) | instalação, configuração, publicação e caminho até a produção |
| [Contexto](docs/contexto.md) | o problema em detalhe e a visão geral (PT e EN) |
| [Segurança](SECURITY.md) | como avisar uma falha e o que protege o projeto |
| [Como contribuir](CONTRIBUTING.md) | ambiente, verificações e padrão de commits |
| [Changelog](CHANGELOG.md) | histórico de mudanças |

## 🗺️ Roadmap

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

## 👤 Licença e autor

Distribuído sob a licença [MIT](LICENSE). Empresas, CNPJs, CPF e valores são fictícios.

**Diego Michelsen** · [Portfólio](https://diegomichelsen.github.io/) · [LinkedIn](https://www.linkedin.com/in/diegomichelsen/)
