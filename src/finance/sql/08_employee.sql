-- WWI employees with the HR attributes stored as JSON in Application.People.CustomFields.
WITH p AS (
    SELECT person_id, full_name, is_salesperson,
           get_json_object(custom_fields, '$.Title')                                  AS title,
           to_date(get_json_object(custom_fields, '$.HireDate'))                     AS hire_date,
           CAST(get_json_object(custom_fields, '$.CommissionRate') AS DECIMAL(5, 2)) AS commission_rate_pct,
           get_json_object(custom_fields, '$.PrimarySalesTerritory')                 AS sales_territory
    FROM {catalog}.silver.person
    WHERE is_employee
)
SELECT
    p.person_id, p.full_name, p.title, p.hire_date, p.is_salesperson, p.sales_territory,
    coalesce(p.commission_rate_pct, 0)                                         AS commission_rate_pct,
    coalesce(d.department, CASE WHEN p.is_salesperson THEN '{default_sales_department}' END, 'FIN') AS department,
    CAST(s.annual_salary AS DECIMAL(18, 2))                                    AS annual_salary_fy2013
FROM p
LEFT JOIN ({ref_employee_department}) d ON d.person_id = p.person_id
LEFT JOIN ({ref_salary_by_title}) s ON s.title = p.title
