"""
comissoes.py — Regras de liberação de comissão e situação de pagamento da OS.

A comissão do mecânico é CALCULADA ao finalizar a OS (ordem_servico.py) e
pode ser LIBERADA em dois momentos, conforme a configuração "comissao_momento":
  - "finalizacao" (padrão): liberada na hora em que é calculada;
  - "recebimento": fica pendente até a OS ser paga (Caixa ou baixa no
    Financeiro) e volta a pendente se o pagamento for estornado.

O pagamento é feito no orçamento (financeiro.os_id = orçamento), que guarda as
OS ligadas a ele em os_referencia. Por isso a situação de pagamento é sempre
propagada para o registro pago e para as OS vinculadas.
"""

import json

from database.database import query


def comissao_no_recebimento():
    """True quando a comissão só é liberada com o pagamento da OS."""
    from api.configuracoes import obter_config
    cfg = obter_config()
    # Sem caixa o sistema não registra pagamentos: a comissão nunca seria liberada
    if (cfg.get("modo_financeiro") or "completo") == "sem_caixa":
        return False
    return (cfg.get("comissao_momento") or "finalizacao") == "recebimento"


def ids_vinculados(os_id):
    """O registro informado + as OS ligadas a ele (os_referencia do orçamento)."""
    if not os_id:
        return []
    ids = [int(os_id)]
    reg = query("SELECT os_referencia FROM ordens_servico WHERE id=?", (os_id,), fetchone=True)
    try:
        for r in json.loads((reg or {}).get("os_referencia") or "[]"):
            rid = r.get("id") if isinstance(r, dict) else r
            if rid and int(rid) not in ids:
                ids.append(int(rid))
    except (ValueError, TypeError):
        pass
    return ids


def os_quitada(os_id):
    """True quando nenhuma conta a receber desse registro está em aberto (carnê: todas as parcelas)."""
    r = query("SELECT COUNT(*) AS n FROM financeiro WHERE tipo='receber' AND os_id=? "
              "AND status IN ('aberto','parcial','atrasado')", (os_id,), fetchone=True)
    return not (r or {}).get("n")


def registrar_recebimento_os(os_id, momento):
    """Chamada após uma baixa/recebimento: marca paga só se tudo estiver quitado."""
    if os_id and os_quitada(os_id):
        atualizar_pagamento_os(os_id, True, momento)


def atualizar_pagamento_os(os_id, pago, momento):
    """
    Marca a OS/orçamento (e as OS vinculadas) como paga ou pendente e
    libera/devolve a pendente as comissões delas, conforme a configuração.
    """
    ids = ids_vinculados(os_id)
    if not ids:
        return
    marcas = ",".join("?" * len(ids))
    if pago:
        query(f"UPDATE ordens_servico SET status_pagamento='pago', pago_em=? WHERE id IN ({marcas})",
              (momento, *ids), commit=True)
        query(f"UPDATE comissoes SET liberada_em=? WHERE origem='os' AND liberada_em IS NULL "
              f"AND origem_id IN ({marcas})", (momento, *ids), commit=True)
    else:
        query(f"UPDATE ordens_servico SET status_pagamento='pendente', pago_em=NULL WHERE id IN ({marcas})",
              ids, commit=True)
        if comissao_no_recebimento():
            query(f"UPDATE comissoes SET liberada_em=NULL WHERE origem='os' "
                  f"AND origem_id IN ({marcas})", ids, commit=True)
    # Programa de fidelidade: pontua o registro pago (ou retira no estorno).
    # Falha aqui nunca pode impedir o recebimento/estorno.
    try:
        from api import fidelidade
        if pago:
            fidelidade.creditar_pagamento(os_id)
        else:
            fidelidade.estornar_pagamento(os_id)
    except Exception:
        import traceback
        traceback.print_exc()


def liberar_ao_gerar(os_reg, momento):
    """Data de liberação de uma comissão recém-calculada (None = pendente)."""
    if not comissao_no_recebimento():
        return momento
    # Pagamento pode ter vindo antes da finalização (orçamento pago primeiro)
    return momento if (os_reg or {}).get("status_pagamento") == "pago" else None
