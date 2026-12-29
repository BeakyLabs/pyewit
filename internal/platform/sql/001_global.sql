CREATE TABLE organizations (
 id bigint PRIMARY KEY CHECK(id > 0),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','activating','ready','failed')),
 isolating boolean NOT NULL DEFAULT false,
 reactivate boolean NOT NULL DEFAULT false,
 sealed bytea,
 generation bigint NOT NULL DEFAULT 0,
 reissue boolean NOT NULL DEFAULT false,
 suspended boolean NOT NULL DEFAULT false,
 CHECK ((generation=0 AND sealed IS NULL) OR (generation>0 AND sealed IS NOT NULL))
);
CREATE TABLE installation (
 singleton boolean PRIMARY KEY CHECK(singleton),
 compatible boolean NOT NULL,
 global_version int NOT NULL CHECK(global_version > 0),
 tenant_version text[] NOT NULL,
 installation_id uuid NOT NULL DEFAULT gen_random_uuid(),
 key_version bigint NOT NULL DEFAULT 1 CHECK(key_version>0),
 key_check bytea
);
INSERT INTO installation(singleton,compatible,global_version,tenant_version)
 VALUES(true,false,1,'{}');

-- Provisioning reserves metadata and requests activation without caller-supplied SQL.
CREATE FUNCTION activate(target bigint) RETURNS void
 LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
 AS 'UPDATE forgia.organizations SET state = ''activating'' WHERE id = target AND state = ''pending''';
GRANT USAGE ON SCHEMA forgia TO forgia_provision, forgia_app;
GRANT INSERT(id) ON organizations TO forgia_provision;
GRANT EXECUTE ON FUNCTION activate(bigint) TO forgia_provision;
CREATE VIEW directory AS
 SELECT id,state,CASE WHEN state='ready' AND NOT suspended THEN sealed END AS envelope,
 generation,isolating,suspended FROM organizations WHERE (SELECT compatible FROM installation);
GRANT SELECT ON directory, installation, history TO forgia_app;

-- Caller supplies only an authenticated envelope and a salted SCRAM verifier.
CREATE FUNCTION install_login(target bigint, prior bigint, payload bytea, verifier text)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $login$
DECLARE
 account name := 'forgia_'||target;
 tenant name := 'org_'||target;
 entry forgia.organizations;
BEGIN
 SELECT * INTO STRICT entry FROM forgia.organizations WHERE id=target FOR UPDATE;
 IF entry.isolating OR entry.generation<>prior OR entry.state NOT IN ('activating','failed') THEN
   RAISE EXCEPTION 'login transition refused';
 END IF;
 IF to_regrole(account) IS NULL AND to_regnamespace(tenant) IS NULL AND prior=0 THEN
   EXECUTE format('CREATE ROLE %I NOLOGIN NOINHERIT',account);
   EXECUTE format('GRANT CONNECT ON DATABASE forgia TO %I',account);
   EXECUTE format('CREATE SCHEMA %I',tenant);
   EXECUTE format('CREATE TABLE %I.history(version int PRIMARY KEY, checksum text NOT NULL)',tenant);
   entry.reactivate:=true;
 ELSIF entry.state='activating' OR NOT EXISTS (SELECT FROM pg_roles WHERE rolname=account AND NOT rolcanlogin) THEN
   RAISE EXCEPTION 'login conflict';
 END IF;
 EXECUTE format('ALTER ROLE %I PASSWORD %L',account,verifier);
 UPDATE forgia.organizations SET sealed=payload,generation=prior+1,reissue=false,
   state='failed',reactivate=entry.reactivate WHERE id=target;
END
$login$;
