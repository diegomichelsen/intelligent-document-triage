# Contexto do projeto

[← Voltar ao README](../README.md)

## Visão geral

**PT-BR** · Triagem inteligente de documentos orquestrada pelo n8n: os arquivos chegam pelo Google Drive, por anexos de e-mail e pelo ERP, são deduplicados por hash, lidos (texto do PDF ou OCR), classificados por um agente com RAG (Claude ou modo simulado), validados campo a campo e arquivados sozinhos com nome padrão ou enviados para revisão humana, com trilha de auditoria completa.

**EN** · Intelligent document triage orchestrated by n8n: files arrive from Google Drive, e-mail attachments and an ERP webhook, get deduplicated by hash, read (PDF text or OCR), classified by a RAG-grounded agent (Claude or a deterministic simulated mode), validated field by field (CNPJ, CPF, dates, totals) and either auto-archived with a standard name or sent to a human review queue, with a full audit trail. Demo data is fictional.

> **Dados 100% fictícios.** Empresas, CNPJs, CPF e valores foram inventados por `src/gerar_dados.py` (seed fixa). Veja [Do demo à produção](operacao.md#do-demo-à-produção) para ligar nos sistemas reais.

## O problema

Notas fiscais, contratos, comprovantes e documentos pessoais chegam por canais diferentes (pasta do Drive, caixa de e-mail, ERP). Alguém precisa abrir um por um, descobrir o que é, conferir CNPJ, datas e valores, renomear, mover para a pasta certa e avisar quando algo está errado. É lento, sujeito a erro de digitação, arquivos se perdem ou são processados duas vezes, e documentos com dados pessoais ficam em pastas abertas.

Esta automação faz a triagem de ponta a ponta e deixa para a pessoa só o que precisa de julgamento: a fila de revisão, com o motivo de cada pendência.
