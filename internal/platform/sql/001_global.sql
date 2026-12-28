CREATE TABLE organizations (
 id bigint PRIMARY KEY CHECK(id > 0),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','activating','ready','failed')),
 secret text UNIQUE,
 CHECK (state='failed' OR (state IN ('pending','activating')) = (secret IS NULL))
);
CREATE TABLE installation (singleton boolean PRIMARY KEY CHECK(singleton), compatible boolean NOT NULL, tenant_version text[]);
INSERT INTO installation VALUES(true,false,NULL);

-- Provisioning reserves metadata and requests activation without caller-supplied SQL.
CREATE FUNCTION activate(target bigint) RETURNS void
 LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
 AS 'UPDATE forgia.organizations SET state = ''activating'' WHERE id = target AND state = ''pending''';
GRANT USAGE ON SCHEMA forgia TO forgia_provision, forgia_app;
GRANT INSERT(id) ON organizations TO forgia_provision;
GRANT EXECUTE ON FUNCTION activate(bigint) TO forgia_provision;
