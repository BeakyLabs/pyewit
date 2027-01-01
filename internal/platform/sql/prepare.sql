DO $prepare$
DECLARE
 target bigint := %d;
 account name := 'pyewit_' || target;
 entry pyewit.organizations;
BEGIN
 SELECT * INTO STRICT entry FROM pyewit.organizations WHERE id=target FOR UPDATE;
 IF entry.isolating OR entry.suspended OR entry.sealed IS NULL OR entry.reissue THEN
   RAISE EXCEPTION 'login unavailable';
 END IF;
 IF (entry.state='ready' AND NOT has_schema_privilege(account,'org_'||target,'USAGE'))
    OR (to_regclass('org_'||target||'.identity') IS NOT NULL AND
        NOT has_table_privilege(account,'org_'||target||'.identity','SELECT')) THEN
   RAISE EXCEPTION 'organization privileges withdrawn';
 END IF;
 IF entry.reactivate THEN
   EXECUTE format('ALTER ROLE %%I LOGIN',account);
 ELSIF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=account AND rolcanlogin) THEN
   RAISE EXCEPTION 'organization login unavailable';
 END IF;
END
$prepare$;
