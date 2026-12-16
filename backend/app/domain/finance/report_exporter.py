from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Any
from xml.sax.saxutils import escape

from app.domain.dates import DateRange, YearMonth
from app.domain.enums import CreditAdjustmentKind, FinancialMode
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.financial_report_engine import FinancialReportEngine, ReportFilter
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.models import FinanceSnapshot
from app.domain.money import format_cents_as_plain_decimal


class ExportScope(StrEnum):
    COMPLETE = "COMPLETE"
    PERIOD = "PERIOD"


@dataclass(frozen=True)
class ReportExportOptions:
    scope: ExportScope = ExportScope.COMPLETE
    mode: FinancialMode = FinancialMode.BUDGET
    as_of_date: date = date.today()
    start_date: date | None = None
    end_date: date | None = None


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def neutralize_csv_cell(value: str) -> str:
    """Prevent spreadsheet formula injection in CSV exports (Android parity)."""
    if not value:
        return ""
    if value[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value


def _cents_num(cents: int) -> tuple[str, str]:
    """Return ('n', plain_decimal_string) for exact numeric Excel cell."""
    return ("n", format_cents_as_plain_decimal(cents))


def _text_cell(val: Any) -> tuple[str, str]:
    return ("s", "" if val is None else str(val))


def _col_letter(idx: int) -> str:
    """1-based column index to Excel column letters (A, B, ..., Z, AA, ...)."""
    res = ""
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _build_worksheet_xml(headers: list[str], rows: list[list[tuple[str, str]]]) -> bytes:
    """Build strict OpenXML worksheet with inlineStr (never <f>), frozen header, and autoFilter."""
    col_count = max(1, len(headers))
    last_col = _col_letter(col_count)
    last_row = max(1, len(rows) + 1)

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetViews><sheetView workbookViewId=\"0\">",
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>',
        "</sheetView></sheetViews>",
        "<sheetData>",
    ]

    # Header row (style s="1")
    parts.append('<row r="1">')
    for c_idx, h in enumerate(headers, start=1):
        ref = f"{_col_letter(c_idx)}1"
        parts.append(f'<c r="{ref}" t="inlineStr" s="1"><is><t>{escape(h)}</t></is></c>')
    parts.append("</row>")

    # Data rows
    for r_idx, row in enumerate(rows, start=2):
        parts.append(f'<row r="{r_idx}">')
        for c_idx, (kind, raw_val) in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if kind == "n":
                parts.append(f'<c r="{ref}" s="2"><v>{escape(raw_val)}</v></c>')
            elif kind == "i":
                parts.append(f'<c r="{ref}"><v>{escape(raw_val)}</v></c>')
            else:
                parts.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(raw_val)}</t></is></c>')
        parts.append("</row>")

    parts.append("</sheetData>")
    parts.append(f'<autoFilter ref="A1:{last_col}{last_row}"/>')
    parts.append("</worksheet>")
    return "".join(parts).encode("utf-8")


def _in_scope(d: date, options: ReportExportOptions) -> bool:
    if options.scope == ExportScope.COMPLETE or options.start_date is None or options.end_date is None:
        return True
    return options.start_date <= d <= options.end_date


def export_xlsx_bytes(snapshot: FinanceSnapshot, options: ReportExportOptions) -> bytes:
    """Export 20-sheet OpenXML XLSX with 1:1 Android parity and zero formula injection."""
    today = options.as_of_date
    dr_start = options.start_date or YearMonth.from_date(today).at_day(1)
    dr_end = options.end_date or YearMonth.from_date(today).at_end_of_month()
    period_range = DateRange(dr_start, dr_end)

    acc_map = {a.id: a.name for a in snapshot.accounts}
    cat_map = {c.id: c.name for c in snapshot.categories}
    card_map = {c.id: c.name for c in snapshot.credit_cards}
    loan_map = {l.id: l.name for l in snapshot.loans}
    goal_map = {g.id: g.name for g in snapshot.goals}
    rule_map = {r.id: r.description for r in snapshot.recurring_rules}
    purchase_map = {p.id: p.description for p in snapshot.credit_purchases}
    inv_map = {i.id: f"{card_map.get(i.card_id, i.card_id)} ({i.cycle})" for i in snapshot.invoices}

    consolidated = AccountBalanceEngine.compute_consolidated(snapshot, today, include_archived=True)
    report = FinancialReportEngine.compute_period_report(
        snapshot,
        ReportFilter(date_range=period_range, mode=options.mode),
        today,
    )
    inv_summaries = CreditCardEngine.build_invoice_summaries(snapshot, today)
    loan_summaries = LoanEngine.build_loan_summaries(snapshot, today)

    # 1. Resumo
    resumo_rows = [
        [_text_cell("Modo financeiro"), _text_cell(options.mode.value)],
        [_text_cell("Escopo"), _text_cell(options.scope.value)],
        [_text_cell("Período inicial"), _text_cell(dr_start.isoformat())],
        [_text_cell("Período final"), _text_cell(dr_end.isoformat())],
        [_text_cell("Saldo consolidado (R$)"), _cents_num(consolidated.total_balance_cents)],
        [_text_cell("Total reservado em metas (R$)"), _cents_num(consolidated.total_reserved_cents)],
        [_text_cell("Saldo livre consolidado (R$)"), _cents_num(consolidated.total_free_balance_cents)],
        [_text_cell("Receitas no período (R$)"), _cents_num(report.income_cents)],
        [_text_cell("Despesas brutas no período (R$)"), _cents_num(report.gross_expense_cents)],
        [_text_cell("Estornos no período (R$)"), _cents_num(report.refunds_cents)],
        [_text_cell("Descontos por antecipação no período (R$)"), _cents_num(report.anticipation_discounts_cents)],
        [_text_cell("Outras reduções de dívida no período (R$)"), _cents_num(report.other_debt_reductions_cents)],
        [_text_cell("Despesas líquidas no período (R$)"), _cents_num(report.expense_cents)],
        [_text_cell("Resultado do período (R$)"), _cents_num(report.result_cents)],
        [_text_cell("Dívida em cartões (R$)"), _cents_num(report.total_credit_card_debt_cents)],
        [_text_cell("Dívida em empréstimos (R$)"), _cents_num(report.total_loan_debt_cents)],
        [_text_cell("Dívida total restante (R$)"), _cents_num(report.total_debt_remaining_cents)],
    ]

    # 2. Contas
    contas_rows = [
        [
            _text_cell(s.account.id),
            _text_cell(s.account.name),
            _text_cell(s.account.type.value),
            _text_cell(s.account.opening_date.isoformat()),
            _cents_num(s.account.opening_balance_cents),
            _cents_num(s.current_balance_cents),
            _cents_num(s.reserved_cents),
            _cents_num(s.free_balance_cents),
            _text_cell("Sim" if s.account.archived else "Não"),
        ]
        for s in consolidated.account_summaries
    ]

    # 3. Categorias
    categorias_rows = [
        [
            _text_cell(c.id),
            _text_cell(c.type.value),
            _text_cell(c.name),
            _text_cell("Sim" if c.archived else "Não"),
        ]
        for c in snapshot.categories
    ]

    # 4. Movimentações
    mov_rows = [
        [
            _text_cell(tx.id),
            _text_cell(tx.date.isoformat()),
            _text_cell(tx.type.value),
            _text_cell(tx.direction.value),
            _text_cell(tx.description),
            _text_cell(acc_map.get(tx.account_id, tx.account_id)),
            _text_cell(cat_map.get(tx.category_id or "", "")),
            _text_cell(tx.detail or ""),
            _cents_num(tx.amount_cents),
            _text_cell(tx.note or ""),
        ]
        for tx in snapshot.transactions
        if _in_scope(tx.date, options)
    ]

    # 5. Transferências
    transf_rows = [
        [
            _text_cell(tr.id),
            _text_cell(tr.date.isoformat()),
            _text_cell(acc_map.get(tr.from_account_id, tr.from_account_id)),
            _text_cell(acc_map.get(tr.to_account_id, tr.to_account_id)),
            _cents_num(tr.amount_cents),
            _text_cell(tr.note or ""),
        ]
        for tr in snapshot.transfers
        if _in_scope(tr.date, options)
    ]

    # 6. Cartões
    card_summaries = CreditCardEngine.build_card_summaries(snapshot, today)
    cartoes_rows = [
        [
            _text_cell(cs.card.id),
            _text_cell(cs.card.name),
            _text_cell(acc_map.get(cs.card.account_id, cs.card.account_id)),
            ("i", str(cs.card.closing_day)),
            ("i", str(cs.card.due_day)),
            _cents_num(cs.card.limit_cents) if cs.card.limit_cents is not None else _text_cell(""),
            _cents_num(cs.open_debt_cents),
            _text_cell("Sim" if cs.card.archived else "Não"),
        ]
        for cs in card_summaries
    ]

    # 7. Compras
    compras_rows = [
        [
            _text_cell(p.id),
            _text_cell(p.date.isoformat()),
            _text_cell(card_map.get(p.card_id, p.card_id)),
            _text_cell(cat_map.get(p.category_id, p.category_id)),
            _text_cell(p.description),
            _text_cell(p.detail or ""),
            _cents_num(p.total_cents),
            ("i", str(p.installment_count)),
            _text_cell(str(p.first_cycle)),
            _text_cell(p.note or ""),
        ]
        for p in snapshot.credit_purchases
        if _in_scope(p.date, options)
    ]

    # 8. Parcelas cartão
    parcelas_cartao_rows = [
        [
            _text_cell(ci.id),
            _text_cell(purchase_map.get(ci.purchase_id, ci.purchase_id)),
            _text_cell(inv_map.get(ci.invoice_id, ci.invoice_id)),
            ("i", str(ci.sequence)),
            _cents_num(ci.amount_cents),
            _cents_num(ci.historical_paid_cents),
        ]
        for ci in snapshot.credit_installments
    ]

    # 9. Faturas
    faturas_rows = [
        [
            _text_cell(inv.invoice.id),
            _text_cell(inv.card.name),
            _text_cell(str(inv.invoice.cycle)),
            _text_cell(inv.invoice.closing_date.isoformat()),
            _text_cell(inv.invoice.due_date.isoformat()),
            _cents_num(inv.gross_cents),
            _cents_num(inv.adjustment_cents),
            _cents_num(inv.net_total_cents),
            _cents_num(inv.total_paid_cents),
            _cents_num(inv.remaining_cents),
            _text_cell(inv.status.value),
        ]
        for inv in inv_summaries
        if _in_scope(inv.invoice.due_date, options)
    ]

    # 10. Pagamentos fatura
    pag_fatura_rows = [
        [
            _text_cell(ip.id),
            _text_cell(ip.date.isoformat()),
            _text_cell(inv_map.get(ip.invoice_id, ip.invoice_id)),
            _text_cell(acc_map.get(ip.account_id, ip.account_id)),
            _cents_num(ip.amount_cents),
            _text_cell(ip.note or ""),
        ]
        for ip in snapshot.invoice_payments
        if _in_scope(ip.date, options)
    ]

    # 11. Empréstimos
    emprestimos_rows = [
        [
            _text_cell(ls.loan.id),
            _text_cell(ls.loan.lender),
            _text_cell(ls.loan.name),
            _text_cell(ls.loan.date.isoformat()),
            _cents_num(ls.total_contracted_cents),
            _cents_num(ls.total_discounted_cents),
            _cents_num(ls.total_paid_cents),
            _cents_num(ls.remaining_cents),
            _text_cell("Sim" if ls.is_paid_off else "Não"),
        ]
        for ls in loan_summaries
    ]

    # 12. Parcelas empréstimo
    parc_emp_rows = [
        [
            _text_cell(inst.installment.id),
            _text_cell(ls.loan.name),
            ("i", str(inst.installment.sequence)),
            _text_cell(inst.installment.due_date.isoformat()),
            _cents_num(inst.installment.amount_cents),
            _cents_num(inst.adjusted_reduction_cents),
            _cents_num(inst.total_paid_cents),
            _cents_num(inst.remaining_cents),
            _text_cell(inst.state.value),
        ]
        for ls in loan_summaries
        for inst in ls.installments
        if _in_scope(inst.installment.due_date, options)
    ]

    # 13. Pagamentos empréstimo
    pag_emp_rows = [
        [
            _text_cell(lp.id),
            _text_cell(lp.date.isoformat()),
            _text_cell(lp.installment_id),
            _text_cell(acc_map.get(lp.account_id, lp.account_id)),
            _cents_num(lp.amount_cents),
            _text_cell(lp.note or ""),
        ]
        for lp in snapshot.loan_payments
        if _in_scope(lp.date, options)
    ]

    # 14. Recorrências
    recorr_rows = [
        [
            _text_cell(rr.id),
            _text_cell(rr.type.value),
            _text_cell(rr.payment_method.value),
            _text_cell(rr.description),
            _text_cell(cat_map.get(rr.category_id, rr.category_id)),
            _cents_num(rr.expected_amount_cents),
            _text_cell(rr.frequency.value),
            ("i", str(rr.interval_value)),
            _text_cell(rr.start_date.isoformat()),
            _text_cell(rr.end_date.isoformat() if rr.end_date else ""),
            _text_cell("Sim" if rr.active else "Não"),
        ]
        for rr in snapshot.recurring_rules
    ]

    # 15. Ocorrências
    ocorr_rows = [
        [
            _text_cell(occ.id),
            _text_cell(rule_map.get(occ.rule_id, occ.rule_id)),
            _text_cell(occ.planned_date.isoformat()),
            _text_cell(occ.effective_date.isoformat()),
            _cents_num(occ.planned_amount_cents),
            _text_cell(occ.status.value),
            _text_cell(occ.override_description or ""),
        ]
        for occ in snapshot.recurring_occurrences
        if _in_scope(occ.effective_date, options)
    ]

    # 16. Orçamentos
    orc_rows = [
        [
            _text_cell(b.id),
            _text_cell(str(b.year_month)),
            _text_cell(cat_map.get(b.category_id, b.category_id)),
            _cents_num(b.limit_cents),
            ("i", str(b.warning_threshold_percent)),
            ("i", str(b.exceeded_threshold_percent)),
            _text_cell("Sim" if b.repeat_following_months else "Não"),
        ]
        for b in snapshot.budgets
    ]

    # 17. Metas
    metas_rows = [
        [
            _text_cell(g.id),
            _text_cell(g.name),
            _cents_num(g.target_cents),
            _text_cell(g.deadline.isoformat() if g.deadline else ""),
            _text_cell(g.state.value),
            _text_cell(g.note or ""),
        ]
        for g in snapshot.goals
    ]

    # 18. Reservas
    reservas_rows = [
        [
            _text_cell(ev.id),
            _text_cell(ev.date.isoformat()),
            _text_cell(goal_map.get(ev.goal_id, ev.goal_id)),
            _text_cell(acc_map.get(ev.account_id, ev.account_id)),
            _cents_num(ev.signed_amount_cents),
            _text_cell(ev.note or ""),
        ]
        for ev in snapshot.goal_reservation_events
        if _in_scope(ev.date, options)
    ]

    # 19. Ajustes (estornos/descontos cartão + descontos empréstimo)
    ajustes_rows = [
        [
            _text_cell(
                "CARTAO_DESCONTO_ANTECIPACAO"
                if a.kind == CreditAdjustmentKind.ANTICIPATION_DISCOUNT
                else "CARTAO_ESTORNO"
            ),
            _text_cell(a.id),
            _text_cell(a.date.isoformat()),
            _text_cell(purchase_map.get(a.purchase_id, a.purchase_id)),
            _cents_num(a.amount_cents),
            _text_cell(a.reason),
        ]
        for a in snapshot.credit_adjustments
        if _in_scope(a.date, options)
    ] + [
        [
            _text_cell(
                "EMPRESTIMO_QUITACAO_DESCONTO"
                if la.settlement_group_id is not None
                else (
                    "EMPRESTIMO_DESCONTO_ANTECIPACAO"
                    if la.anticipation_id is not None
                    else "EMPRESTIMO_DESCONTO"
                )
            ),
            _text_cell(la.id),
            _text_cell(la.date.isoformat()),
            _text_cell(loan_map.get(la.loan_id, la.loan_id)),
            _cents_num(la.reduction_cents),
            _text_cell(la.reason),
        ]
        for la in snapshot.loan_adjustments
        if _in_scope(la.date, options)
    ]

    # 20. Metadados
    meta_rows = [
        [_text_cell("Aplicação"), _text_cell("app-financas-web")],
        [_text_cell("Versão contrato"), _text_cell("1.0.0")],
        [_text_cell("Data referência"), _text_cell(today.isoformat())],
        [_text_cell("Exportado em (UTC)"), _text_cell(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))],
        [_text_cell("Escopo"), _text_cell(options.scope.value)],
        [_text_cell("Modo financeiro"), _text_cell(options.mode.value)],
    ]

    sheets: list[tuple[str, list[str], list[list[tuple[str, str]]]]] = [
        ("Resumo", ["Indicador", "Valor"], resumo_rows),
        ("Contas", ["ID", "Nome", "Tipo", "Data inicial", "Saldo inicial", "Saldo atual", "Reservado", "Saldo livre", "Arquivada"], contas_rows),
        ("Categorias", ["ID", "Tipo", "Nome", "Arquivada"], categorias_rows),
        ("Movimentações", ["ID", "Data", "Tipo", "Direção", "Descrição", "Conta", "Categoria", "Detalhe", "Valor (R$)", "Observação"], mov_rows),
        ("Transferências", ["ID", "Data", "Origem", "Destino", "Valor (R$)", "Observação"], transf_rows),
        ("Cartões", ["ID", "Nome", "Conta vinculada", "Dia fechamento", "Dia vencimento", "Limite (R$)", "Dívida aberta (R$)", "Arquivado"], cartoes_rows),
        ("Compras", ["ID", "Data", "Cartão", "Categoria", "Descrição", "Detalhe", "Total (R$)", "Parcelas", "1º Ciclo", "Observação"], compras_rows),
        ("Parcelas cartão", ["ID", "Compra", "Fatura", "Parcela", "Valor (R$)", "Pago histórico (R$)"], parcelas_cartao_rows),
        ("Faturas", ["ID", "Cartão", "Ciclo", "Fechamento", "Vencimento", "Bruto (R$)", "Estornos (R$)", "Líquido (R$)", "Pago (R$)", "Restante (R$)", "Status"], faturas_rows),
        ("Pagamentos fatura", ["ID", "Data", "Fatura", "Conta", "Valor (R$)", "Observação"], pag_fatura_rows),
        ("Empréstimos", ["ID", "Instituição", "Nome", "Data", "Total contratado (R$)", "Descontos (R$)", "Pago (R$)", "Restante (R$)", "Quitado"], emprestimos_rows),
        ("Parcelas empréstimo", ["ID", "Empréstimo", "Parcela", "Vencimento", "Valor (R$)", "Desconto (R$)", "Pago (R$)", "Restante (R$)", "Status"], parc_emp_rows),
        ("Pagamentos empréstimo", ["ID", "Data", "Parcela ID", "Conta", "Valor (R$)", "Observação"], pag_emp_rows),
        ("Recorrências", ["ID", "Tipo", "Meio", "Descrição", "Categoria", "Valor previsto (R$)", "Frequência", "Intervalo", "Início", "Fim", "Ativa"], recorr_rows),
        ("Ocorrências", ["ID", "Recorrência", "Data planejada", "Data efetiva", "Valor previsto (R$)", "Status", "Descrição"], ocorr_rows),
        ("Orçamentos", ["ID", "Competência", "Categoria", "Limite (R$)", "Alerta (%)", "Excedido (%)", "Repetir"], orc_rows),
        ("Metas", ["ID", "Nome", "Objetivo (R$)", "Prazo", "Estado", "Observação"], metas_rows),
        ("Reservas", ["ID", "Data", "Meta", "Conta", "Valor assinado (R$)", "Observação"], reservas_rows),
        ("Ajustes", ["Tipo", "ID", "Data", "Referência", "Valor (R$)", "Motivo"], ajustes_rows),
        ("Metadados", ["Chave", "Valor"], meta_rows),
    ]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        content_types = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        for idx in range(1, len(sheets) + 1):
            content_types.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
        content_types.append("</Types>")
        zf.writestr("[Content_Types].xml", "".join(content_types).encode("utf-8"))

        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        )
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))

        wb_parts = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">',
            "<sheets>",
        ]
        wb_rels = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        ]
        for idx, (name, headers, rows) in enumerate(sheets, start=1):
            wb_parts.append(f'<sheet name="{escape(name)}" sheetId="{idx}" r:id="rId{idx}"/>')
            wb_rels.append(
                f'<Relationship Id="rId{idx}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _build_worksheet_xml(headers, rows))

        wb_parts.append("</sheets></workbook>")
        wb_rels.append(
            f'<Relationship Id="rId{len(sheets) + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        wb_rels.append("</Relationships>")
        zf.writestr("xl/workbook.xml", "".join(wb_parts).encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels).encode("utf-8"))

        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.00"/></numFmts>'
            '<fonts count="2">'
            '<font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font>'
            "</fonts>"
            '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="3">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
            "</cellXfs>"
            "</styleSheet>"
        )
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))

    return buf.getvalue()


def export_csv_bytes(snapshot: FinanceSnapshot, options: ReportExportOptions) -> bytes:
    """Export UTF-8 CSV of transactions with formula-injection neutralization."""
    acc_map = {a.id: a.name for a in snapshot.accounts}
    cat_map = {c.id: c.name for c in snapshot.categories}
    sio = io.StringIO()
    writer = csv.writer(sio, delimiter=";", lineterminator="\n")
    writer.writerow(
        ["ID", "Data", "Tipo", "Direção", "Descrição", "Conta", "Categoria", "Detalhe", "Valor (R$)", "Observação"]
    )
    for tx in sorted(snapshot.transactions, key=lambda t: (t.date, t.id), reverse=True):
        if not _in_scope(tx.date, options):
            continue
        writer.writerow(
            [
                neutralize_csv_cell(tx.id),
                tx.date.isoformat(),
                tx.type.value,
                tx.direction.value,
                neutralize_csv_cell(tx.description),
                neutralize_csv_cell(acc_map.get(tx.account_id, tx.account_id)),
                neutralize_csv_cell(cat_map.get(tx.category_id or "", "")),
                neutralize_csv_cell(tx.detail or ""),
                format_cents_as_plain_decimal(tx.amount_cents),
                neutralize_csv_cell(tx.note or ""),
            ]
        )
    return ("\ufeff" + sio.getvalue()).encode("utf-8")
