-- Run on an isolated masked copy migrated through vehicle_links_01.
-- Amount equality is a review hint, never authorisation to pay or approve.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;

SELECT review_status, cost_type, count(*) AS records, sum(amount) AS amount,
       count(*) FILTER (WHERE ledger_id IS NULL) AS independent
FROM aerial_vehicle_costs
GROUP BY review_status, cost_type
ORDER BY review_status, cost_type;

WITH costs(kind,id,vehicle,amount,ready,fleet) AS (
    SELECT 'fuel',id,vehicle_id,amount,status='approved','ordinary' FROM vehicle_fuel_records
    UNION ALL SELECT 'maintenance',id,vehicle_id,amount,status='approved','ordinary' FROM vehicle_maintenance_records
    UNION ALL SELECT 'certificate',id,vehicle_id,amount,status IN ('active','expired','renewed'),'ordinary' FROM vehicle_certificates
    UNION ALL SELECT 'incident',id,vehicle_id,fine_amount+repair_amount,status IN ('resolved','closed'),'ordinary' FROM vehicle_incidents
    UNION ALL SELECT 'aerial',id,aerial_vehicle_id,amount,review_status='approved','aerial' FROM aerial_vehicle_costs
    UNION ALL SELECT 'advance',p.id,l.aerial_vehicle_id,p.amount,p.review_status='approved','aerial'
        FROM aerial_personnel_expenses p JOIN aerial_daily_ledgers l ON p.ledger_id=l.id
        WHERE p.reimbursement_status='pending_reimbursement'
), used AS (
    SELECT allocation_id, sum(amount) AS amount FROM vehicle_finance_links
    WHERE status='active' GROUP BY allocation_id
), debits AS (
    SELECT DISTINCT e.id, e.entry_date, e.amount, c.vehicle_scope,
           a.id AS allocation_id, a.vehicle_id, a.aerial_id, coalesce(u.amount,0) AS matched
    FROM bank_ledger_entries e
    JOIN finance_categories c ON c.id=e.category_id OR (e.category_id IS NULL AND (
        c.name=e.category OR EXISTS (SELECT FROM finance_category_aliases x WHERE x.category_id=c.id AND x.alias=e.category)))
    LEFT JOIN finance_vehicle_allocations a ON a.entry_id=e.id
    LEFT JOIN used u ON u.allocation_id=a.id
    WHERE e.entry_type='manual' AND e.direction='expense' AND c.vehicle_required
      AND a.refund_of IS NULL AND NOT EXISTS (SELECT FROM payments p WHERE p.bank_ledger_entry_id=e.id)
)
SELECT d.entry_date,d.id,d.amount,d.matched,
       count(c.id) AS equal_amount_hints,
       count(c.id) FILTER (WHERE NOT c.ready) AS unconfirmed,
       CASE WHEN d.matched>0 THEN '已有匹配，核对明细'
            WHEN d.allocation_id IS NULL THEN '尚未确认车辆'
            WHEN count(c.id)>1 THEN '多笔同额，核对凭证'
            WHEN count(c.id)=0 THEN '无同额线索'
            WHEN bool_and(c.ready) THEN '同额线索，待人工核对'
            ELSE '业务未确认' END AS review
FROM debits d LEFT JOIN costs c ON c.amount=d.amount
    AND d.vehicle_scope IN ('both',c.fleet)
    AND (d.allocation_id IS NULL OR (c.fleet='ordinary' AND c.vehicle=d.vehicle_id)
         OR (c.fleet='aerial' AND c.vehicle=d.aerial_id))
GROUP BY d.entry_date,d.id,d.amount,d.matched,d.allocation_id ORDER BY d.entry_date,d.id;
ROLLBACK;
