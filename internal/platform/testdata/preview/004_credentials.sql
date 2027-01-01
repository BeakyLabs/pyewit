-- Replace legacy passwords, including unavailable tenants. Do not copy or
-- encrypt their old values. NOLOGIN and invalidation commit with this script.
ALTER TABLE installation ADD installation_id uuid NOT NULL DEFAULT gen_random_uuid(),
 ADD key_version bigint NOT NULL DEFAULT 1 CHECK(key_version>0),
 ADD key_check bytea;
ALTER TABLE organizations ADD sealed bytea, ADD generation bigint NOT NULL DEFAULT 0,
 ADD reissue boolean NOT NULL DEFAULT false, ADD suspended boolean NOT NULL DEFAULT false,
 ADD CHECK ((generation=0 AND sealed IS NULL) OR (generation>0 AND sealed IS NOT NULL));
DO $legacy$
DECLARE item record;
BEGIN
 FOR item IN SELECT id,state FROM organizations WHERE secret IS NOT NULL LOOP
   UPDATE organizations SET reactivate=(SELECT rolcanlogin FROM pg_roles WHERE rolname='pyewit_'||item.id),
     state='failed',isolating=true WHERE id=item.id;
   EXECUTE format('ALTER ROLE pyewit_%s NOLOGIN PASSWORD NULL',item.id);
   EXECUTE format('REVOKE ALL ON SCHEMA org_%s FROM pyewit_%s',item.id,item.id);
 END LOOP;
END
$legacy$;
DROP VIEW directory;
ALTER TABLE organizations DROP COLUMN secret;
CREATE VIEW directory AS
 SELECT id,state,CASE WHEN state='ready' AND NOT suspended THEN sealed END AS envelope,
 generation,isolating,suspended FROM organizations WHERE (SELECT compatible FROM installation);
GRANT SELECT ON directory TO pyewit_app;

-- Caller supplies only an authenticated envelope and a salted SCRAM verifier.
CREATE FUNCTION install_login(target bigint, prior bigint, payload bytea, verifier text)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $login$
DECLARE
 account name := 'pyewit_'||target;
 tenant name := 'org_'||target;
 entry pyewit.organizations;
BEGIN
 SELECT * INTO STRICT entry FROM pyewit.organizations WHERE id=target FOR UPDATE;
 IF entry.isolating OR entry.generation<>prior OR entry.state NOT IN ('activating','failed') THEN
   RAISE EXCEPTION 'login transition refused';
 END IF;
 IF to_regrole(account) IS NULL AND to_regnamespace(tenant) IS NULL AND prior=0 THEN
   EXECUTE format('CREATE ROLE %I NOLOGIN NOINHERIT',account);
   EXECUTE format('GRANT CONNECT ON DATABASE pyewit TO %I',account);
   EXECUTE format('CREATE SCHEMA %I',tenant);
   EXECUTE format('CREATE TABLE %I.history(version int PRIMARY KEY, checksum text NOT NULL)',tenant);
   entry.reactivate:=true;
 ELSIF entry.state='activating' OR NOT EXISTS (SELECT FROM pg_roles WHERE rolname=account AND NOT rolcanlogin) THEN
   RAISE EXCEPTION 'login conflict';
 END IF;
 EXECUTE format('ALTER ROLE %I PASSWORD %L',account,verifier);
 UPDATE pyewit.organizations SET sealed=payload,generation=prior+1,reissue=false,
   state='failed',reactivate=entry.reactivate WHERE id=target;
END
$login$;
