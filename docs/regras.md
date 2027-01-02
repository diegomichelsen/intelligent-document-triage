# Regras e resultados

[← Voltar ao README](../README.md)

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

## Resultados completos da demonstração

Execução de referência (`python -m src.triagem`, modo simulado, 14 eventos dos 3 canais):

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
