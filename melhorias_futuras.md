# DevSystem PRIME — Melhorias Futuras

*Status revisado em 27/11/2026 comparando com o código.*

**Legenda:** ✅ pronto · 🟨 parcial (o que falta está descrito) · ⬜ não iniciado

---

## 🔴 Alta Prioridade
*Funcionalidades mais pedidas por clientes de oficina*

1. ✅ **Histórico completo do veículo** — Veículos → botão *Histórico*: linha do tempo das OS, peças, serviços, KM de entrada de cada OS, média de km/mês e impressão.
2. ✅ **Controle de garantia** — tela *Garantias* (vigentes/vencidas/acionadas, marca as vencidas sozinha) e card no Dashboard com as garantias que vencem nos próximos 15 dias, com aviso pronto no WhatsApp.
3. ✅ **OS de retorno por garantia** — botão *OS Retorno* na OS finalizada cria nova OS vinculada à original e à garantia.
4. ✅ **Foto do veículo na entrada** — botão *Fotos* na OS (registro de danos com descrição).
5. ✅ **Aniversário do cliente** — card de aniversariantes no Dashboard (com selo de "enviado") e email automático no dia, a partir das 9h de Brasília, no máximo um por ano, registrado no histórico de comunicações; liga/desliga em Configurações → Email.
6. ✅ **Histórico de comunicações** — Clientes → *Histórico*: registro de ligações, WhatsApp, email e visitas.

---

## 🟡 Média Prioridade

7. ✅ **Fluxo de caixa projetado** — Financeiro → aba *Fluxo projetado*: contas em aberto por vencimento e cheques não compensados por "bom para", em 30/60/90 dias, com saldo acumulado a partir do saldo atual informado e alerta de menor saldo.
8. ✅ **Conta corrente do cliente** — Clientes → coluna *Saldo a favor*: extrato e lançamentos manuais. Pagar a mais numa baixa do Financeiro vira saldo; o saldo paga contas no Financeiro ("saldo do cliente") e no Caixa ("Saldo do cliente", sem entrar na gaveta); estorno no Caixa devolve o saldo.
9. ✅ **Comissão sobre recebimento** — Configurações → Modo de Operação → *Comissão do mecânico*: na finalização (padrão) ou no recebimento (pendente até a OS ser paga no Caixa ou no Financeiro, volta a pendente no estorno). Relatório de comissões mostra o liberado no período e o que aguarda pagamento.
10. ✅ **Conciliação bancária** — Financeiro → aba *Conciliação*: importa o extrato OFX (sem duplicar), sugere o lançamento baixado de mesmo valor e data próxima (cartão pelo valor líquido), concilia em lote ou um a um, cria lançamento a partir da transação (tarifas etc.), ignora e desfaz.
11. ✅ **Programa de fidelidade** — Configurações → Modo de Operação (desativado por padrão): pontos quando a OS é paga (Caixa ou Financeiro; o pago com saldo não pontua), estorno retira os pontos, resgate vira saldo a favor do cliente. Clientes → coluna *Pontos* com extrato, resgate e ajuste manual.
12. ✅ **Filtro Kanban por mecânico** — o mecânico vê só as próprias OS; os demais perfis têm o filtro *Mecânico* (inclui "Sem mecânico") na lista e no Kanban, lembrado pelo navegador.

---

## 🟢 Baixa Prioridade
*Implementar quando o cliente pedir*

13. 🟨 **Boletos** — módulo pronto e agnóstico de provedor (gera boleto a partir da conta a receber, baixa via webhook).
    *Falta:* adaptador real do provedor escolhido (Asaas, Efí, Cora, banco…); hoje roda simulado.
14. 🟨 **NFC-e / NFS-e** (a oficina não usa NF-e) — emissão real pelo provedor **BrasilNFe** (Configurações → Provedor fiscal): NFC-e das peças no Caixa e na tela Notas Fiscais, NFS-e dos serviços, consulta, cancelamento, XML e PDF.
    *Falta:* primeiro teste em homologação com o token real e validação dos valores fiscais padrão com o contador.
15. ⬜ **Contabilidade / SPED** — arquivo para o contador (formato depende do cliente).
16. ✅ **Assinatura digital** — OS → botão *Assinatura*: o cliente assina com o dedo na tela (balcão) ou por link enviado no WhatsApp; guarda nome, data/hora, IP, o conteúdo assinado (itens e total) com código de verificação, avisa se a OS mudou depois, e a assinatura sai na impressão da OS.
17. ✅ **App instalável (PWA)** — instala no PC e no celular pelo botão "Instalar app" (manifest + service worker).
18. 🟨 **Notificações em tempo real** — avisos na tela por consulta a cada 30s e **push no PC e no celular** (sino na barra do topo): OS atribuída ao mecânico, orçamento aprovado, diagnóstico registrado e orçamento finalizado, mesmo com o sistema fechado.
    *Falta:* push de agendamento (hoje só a equipe mexe na agenda).
19. ⬜ **Controle de filiais** — painel consolidado (quando tiver cliente com filiais).
20. 🟨 **Integração WhatsApp** — mensagens prontas abrem o WhatsApp (wa.me/Web) em várias telas: OS, cobranças, NPS, lembretes, agendamentos.
    *Falta:* WhatsApp Business API para envio automático, sem clique.

---

## ✅ Extras já entregues

- **Suporte ao Sistema** — tela própria (separada da OS da oficina) para abrir OS com a DevSystem por departamento (Suporte, Desenvolvimento, Financeiro, RH...), com prints e conversa; as OS chegam no SysAdmin. Configurar em Configurações → Suporte DevSystem (endereço + chave gerada no SysAdmin). Acesso padrão: só administrador.
- **Data da última alteração** — coluna *Atualizado em* nas listagens (clientes, veículos, produtos, serviços, OS, orçamentos e financeiro) e linha *Última alteração* nos formulários (inclui agendamentos), preenchida automaticamente pelo banco.

---

*Todas as melhorias são implementáveis no sistema atual sem mudança de arquitetura.*
