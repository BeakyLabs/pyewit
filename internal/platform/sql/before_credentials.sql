-- 004 erases the difference between a ready login with USAGE withdrawn
-- and a failed login fenced by the migrator. Carry only IDs across it.
LOCK TABLE organizations IN ACCESS EXCLUSIVE MODE;
legacy_holds := ARRAY(
 SELECT id FROM organizations WHERE secret IS NOT NULL AND (
   has_schema_privilege('forgia_'||id,'org_'||id,'USAGE') IS DISTINCT FROM (state='ready')
   OR (state='ready' AND (isolating OR reactivate))
 )
);
-- 003 can already have committed a system NOLOGIN. A pre-existing
-- administrative NOLOGIN has no such permission to reactivate.
legacy_resume := ARRAY(
 SELECT id FROM organizations
 WHERE secret IS NOT NULL AND state='failed' AND reactivate
);
