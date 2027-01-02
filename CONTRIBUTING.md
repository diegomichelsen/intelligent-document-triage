# Como contribuir

Sugestões e correções são bem-vindas. Para mudanças grandes, abra antes uma [issue](https://github.com/diegomichelsen/intelligent-document-triage/issues) explicando o problema.

## Preparar o ambiente

Requer Python 3.11 ou mais recente.

```bash
git clone https://github.com/diegomichelsen/intelligent-document-triage.git
cd intelligent-document-triage
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

Para os testes de OCR, instale também o Tesseract com o idioma português (`tesseract-ocr` e `tesseract-ocr-por`). Sem ele, esses testes são pulados.

Nenhuma chave é necessária: sem `ANTHROPIC_API_KEY`, o agente roda em modo simulado.

## Antes de abrir o pull request

Rode as mesmas verificações do CI:

```bash
ruff check src tests scripts
pytest
python scripts/gerar_workflows.py && git diff --exit-code n8n/workflows
```

- Crie uma branch a partir da `main`, por exemplo `feat/novo-tipo-documento` ou `fix/validacao-cnpj`.
- Use [Conventional Commits](https://www.conventionalcommits.org/pt-br/): `feat:`, `fix:`, `docs:`, `test:`, `chore:`.
- Mudou comportamento? Inclua um teste.
- Registre a mudança em [CHANGELOG.md](CHANGELOG.md), na seção **Não lançado**.

## Arquivos gerados

Não edite à mão; altere o gerador e rode de novo:

| Arquivo | Gerado por |
|---|---|
| `n8n/workflows/` | `python scripts/gerar_workflows.py` |
| `docs/resultado.json` e os dados de `docs/index.html` | `python -m src.triagem` |
| `requirements*.txt` | `uv pip compile` (abaixo) |

## Atualizar dependências

As dependências diretas ficam nos arquivos `.in`; os `.txt` guardam as versões exatas. Com o [uv](https://docs.astral.sh/uv/) instalado:

```bash
uv pip compile --universal --python-version 3.11 --upgrade requirements.in -o requirements.txt
uv pip compile --universal --python-version 3.11 --upgrade requirements-dev.in -o requirements-dev.txt
```

## Publicar uma versão

1. Em um pull request, atualize `VERSAO` em `src/config.py` e mova os itens de **Não lançado** para `## [X.Y.Z] - AAAA-MM-DD` no CHANGELOG.
2. Faça o merge. O GitHub Actions cria a tag e a release `vX.Y.Z` com essas notas.

## Segurança e dados

Nunca envie chaves, o arquivo `.env` ou dados reais de clientes. Todos os dados do projeto são fictícios. Achou uma falha? Siga o [SECURITY.md](SECURITY.md).
