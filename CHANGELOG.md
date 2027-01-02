# Changelog

Mudanças relevantes deste projeto. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/), e as versões seguem o [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## Não lançado

### Adicionado

- Política de segurança em `SECURITY.md`, atualizações pelo Dependabot e regra pronta para proteger a `main` em `.github/rulesets/main.json` (2027-01-02).

### Alterado

- Actions do GitHub atualizadas para as versões atuais (2027-01-02).
- A API no Docker roda sem root e as portas só abrem na própria máquina (2027-01-02).

### Segurança

- Python mínimo passa a ser 3.11: o 3.10 saiu de suporte e ficaria preso ao Pillow 12.3.0, que tem falhas conhecidas (2027-01-02).

## [1.0.0] - 2027-01-02

### Adicionado

- Triagem de documentos com n8n, OCR, agente com RAG, validação por campo e revisão humana (2026-12-07).
- Documentação em `docs/`: arquitetura, regras, operação e contexto (2027-01-02).
- Guia de contribuição e este changelog (2027-01-02).
- Release automática quando a versão muda e teste da imagem Docker no CI (2027-01-02).

### Alterado

- README reorganizado, com os detalhes em `docs/` (2027-01-02).
- Dependências com versões exatas; ferramentas de desenvolvimento separadas em `requirements-dev.txt` e fora da imagem Docker (2027-01-02).
- Painel publicado direto no GitHub Pages pelo GitHub Actions; a rotina agendada não grava mais na `main` (2027-01-02).
