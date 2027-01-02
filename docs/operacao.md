# Operação: instalar, configurar e publicar

[← Voltar ao README](../README.md)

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
pip install -r requirements-dev.txt                         # OCR: instale também o tesseract-ocr (+ por)
python -m src.gerar_dados                               # opcional: os dados já estão no repositório
python -m src.triagem                                   # processa o lote e atualiza docs/
pytest                                                  # 33 testes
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

1. **Settings → Pages**: Source **GitHub Actions**.
2. **Actions → Triagem de documentos → Run workflow** (depois roda a cada merge na `main` e todo dia às 08:00 de Brasília).
3. O resultado da rotina vai direto para o painel publicado. Os arquivos em `docs/` são o retrato usado offline e no Docker.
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
