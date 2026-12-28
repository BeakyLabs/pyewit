DO $prepare$
DECLARE
 target bigint := %d;
 tenant text := 'org_' || target;
 account text := 'forgia_' || target;
 entry forgia.organizations;
BEGIN
 SELECT * INTO STRICT entry FROM forgia.organizations WHERE id=target FOR UPDATE;
 IF entry.isolating THEN RAISE EXCEPTION 'unfinished isolation'; END IF;
 IF entry.secret IS NULL THEN
   IF to_regrole(account) IS NOT NULL OR to_regnamespace(tenant) IS NOT NULL THEN
     RAISE EXCEPTION 'organization resource conflict';
   END IF;
   entry.secret := gen_random_uuid()::text;
   EXECUTE format('CREATE ROLE %%I LOGIN NOINHERIT PASSWORD %%L',account,entry.secret);
   EXECUTE format('GRANT CONNECT ON DATABASE forgia TO %%I',account);
   EXECUTE format('CREATE SCHEMA %%I',tenant);
   EXECUTE format('CREATE TABLE %%I.history(version int PRIMARY KEY, checksum text NOT NULL)',tenant);
   UPDATE forgia.organizations SET secret=entry.secret,state='ready' WHERE id=target;
 ELSIF entry.reactivate THEN
   EXECUTE format('ALTER ROLE %%I LOGIN',account);
 ELSIF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=account AND rolcanlogin) THEN
   RAISE EXCEPTION 'organization login unavailable';
 END IF;
END
$prepare$;
