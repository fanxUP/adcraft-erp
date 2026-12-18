"""Pure aerial profit calculations. No session or persistence access."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

VERSION = "aerial-profit-v1"
DETAILS = {
    "vehicle_direct_cost": ("vehicle_costs", "amount", "直接车费"),
    "personnel_wage_amount": ("wages", "final_wage_amount", "工资"),
    "reimbursement_amount": ("expenses", "amount", "垫付"),
    "received_amount": ("settlements", "amount", "实收"),
}


def money(value):
    try:
        amount = Decimal(str(value or 0))
        if amount.is_finite():
            return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        pass
    raise ValueError("金额格式错误")


def profits(data):
    cost = sum(money(data.get(k)) for k in DETAILS if k != "received_amount")
    return {
        "gross_profit": float(money(data.get("received_amount")) - cost),
        "estimated_profit": float(money(data.get("final_amount")) - cost),
    }


def differences(ledger, *, snapshot=False):
    issues = []
    for field, (relation, column, label) in DETAILS.items():
        if snapshot:
            total = money(ledger[field + "_sum"])
            count = ledger[field + "_count"] or 0
            stored = money(ledger[field])
        else:
            rows = getattr(ledger, relation)
            if field in ("vehicle_direct_cost", "reimbursement_amount"):
                rows = [r for r in rows if getattr(r, "review_status", "approved") == "approved"]
            if field == "received_amount":
                rows = [r for r in rows if not getattr(r, "is_voided", False)]
            total = sum((money(getattr(row, column)) for row in rows), Decimal(0))
            count = len(rows)
            stored = money(getattr(ledger, field))
        if total != stored:
            issues.append(
                {
                    "field": field,
                    "label": label,
                    "stored": float(stored),
                    "detail": float(total),
                    "count": count,
                }
            )
    return issues


def verify_detail(ledger, field):
    if any(item["field"] == field for item in differences(ledger)):
        raise ValueError(f"{DETAILS[field][2]}与明细不一致，请先核对原始金额")
