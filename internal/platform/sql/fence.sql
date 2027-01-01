-- Commit denial before taking any snapshot of activity. Only reverse our own
-- NOLOGIN. A pre-existing administrative suspension remains in force.
DO $fence$
DECLARE
 target bigint := %d;
 account name := 'pyewit_' || target;
 tenant name := 'org_' || target;
 active boolean;
BEGIN
 SELECT rolcanlogin INTO active FROM pg_roles WHERE rolname=account;
 IF active IS NOT NULL THEN
   IF to_regnamespace(tenant) IS NOT NULL AND NOT has_schema_privilege(account,tenant,'USAGE') THEN
     UPDATE pyewit.organizations SET suspended=true WHERE id=target AND state='ready';
   END IF;
   EXECUTE format('ALTER ROLE %%I NOLOGIN',account);
   IF to_regnamespace(tenant) IS NOT NULL THEN
     EXECUTE format('REVOKE ALL ON SCHEMA %%I FROM %%I',tenant,account);
   END IF;
 END IF;
 UPDATE pyewit.organizations SET isolating=true,state='failed',
   reactivate=reactivate OR coalesce(active,false) WHERE id=target;
END
$fence$;
