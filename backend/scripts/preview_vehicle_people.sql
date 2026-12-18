-- P2 review only. Never infer an employment relationship from job count.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH candidates AS (
    SELECT p.id, count(e.id) AS matches
    FROM aerial_personnel p
    LEFT JOIN employees e ON e.name = p.name AND e.phone = p.phone
      AND nullif(trim(p.phone), '') IS NOT NULL AND e.deleted_at IS NULL
      AND e.is_active AND e.employment_status = 'active'
      AND (e.resignation_date IS NULL OR e.resignation_date > (now() AT TIME ZONE 'Asia/Shanghai')::date)
    GROUP BY p.id
), jobs AS (
    SELECT personnel_id, count(*) AS jobs, sum(final_amount) AS amount
    FROM aerial_daily_ledgers GROUP BY personnel_id
)
SELECT p.id, p.is_external, c.matches, coalesce(j.jobs,0) AS jobs, coalesce(j.amount,0) AS amount,
    CASE WHEN p.employee_id IS NOT NULL THEN '已绑定'
         WHEN p.deleted_at IS NOT NULL OR p.status <> 'active' THEN '历史档案待核'
         WHEN p.is_external THEN '保留外协'
         WHEN c.matches = 1 THEN '同名同电话候选，待确认'
         WHEN c.matches > 1 THEN '多候选冲突'
         ELSE '用工身份待核' END AS review
FROM aerial_personnel p JOIN candidates c ON c.id=p.id LEFT JOIN jobs j ON j.personnel_id=p.id
WHERE (p.deleted_at IS NULL AND p.status='active') OR j.jobs>0
ORDER BY jobs DESC, p.id;
SELECT count(*) AS drivers, count(employee_id) AS legacy_user_links,
       count(hr_employee_id) AS employee_links FROM vehicle_drivers WHERE deleted_at IS NULL;
ROLLBACK;
