-- make prod-make-admin: grant administrator rights, in the right company.
-- Variables: email, company (a company name or id; may be empty when the
-- database holds exactly one company). Many schools share one server
-- (Phase 15), so "the first company" is never assumed.
SELECT id AS target_company FROM companies
 WHERE id::text = :'company'
    OR lower(company_name) = lower(:'company')
    OR (:'company' = '' AND (SELECT count(*) FROM companies) = 1)
 LIMIT 1 \gset
\if :{?target_company}
UPDATE users SET is_admin = true, company_id = :'target_company'
 WHERE email = :'email' AND (company_id IS NULL OR company_id = :'target_company');
SELECT email, is_admin, company_id FROM users WHERE email = :'email';
\else
\echo 'Name the company: company=<name or id> (there is more than one, or none matches).'
\quit 3
\endif
