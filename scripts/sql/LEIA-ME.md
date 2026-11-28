# Scripts SQL de manutenção

Scripts avulsos para rodar **manualmente** no banco (PostgreSQL do Railway), em
situações pontuais. O sistema **não** executa nada desta pasta sozinho.

| Arquivo | O que faz |
|---|---|
| `converter_maiusculas.sql` | Converte os textos de fornecedores e produtos para MAIÚSCULAS. |
| `limpar_dados_de_teste.sql` | ⚠️ **APAGA** OS, orçamentos, agendamentos, caixa, financeiro, estoque, produtos e importações de XML, e zera as numerações. Usado para limpar dados de teste antes de começar a usar o sistema de verdade. |

## Antes de rodar qualquer script

1. **Faça um backup** em Configurações → Backup do Banco de Dados (e baixe o arquivo).
2. Confira se está conectado no banco certo (produção × teste).
3. Os comandos `ALTER SEQUENCE` são do PostgreSQL; no SQLite local eles não funcionam.
