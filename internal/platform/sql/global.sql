-- A missing namespace is fresh only on an otherwise empty installation.
-- Same ordinal with different bytes is never an upgrade path.
DO $init$
DECLARE
 globals text[] := '{%s}';
 tenants text[] := '{%s}';
BEGIN
 IF cardinality(globals)=0 OR cardinality(tenants)=0 THEN
   RAISE EXCEPTION 'missing migration set';
 END IF;
 IF to_regnamespace('pyewit') IS NULL THEN
   IF EXISTS (SELECT FROM pg_namespace WHERE nspname ~ '^org_[0-9]+$')
      OR EXISTS (SELECT FROM pg_roles WHERE rolname ~ '^pyewit_[0-9]+$') THEN
     RAISE EXCEPTION 'orphan organization';
   END IF;
   CREATE SCHEMA pyewit;
   CREATE TABLE pyewit.history(version int PRIMARY KEY, checksum text NOT NULL);
 ELSE
   -- Check the previously committed target, even on interrupted runs.
   -- The batch below also verifies each applied global ordinal and digest.
   IF NOT EXISTS (
     SELECT FROM pyewit.installation
     WHERE singleton AND global_version=(SELECT count(*) FROM pyewit.history)
       AND global_version BETWEEN 1 AND cardinality(globals)
       AND cardinality(tenant_version)>0
       AND tenant_version=tenants[1:cardinality(tenant_version)]
   ) THEN
     RAISE EXCEPTION 'incompatible migration set';
   END IF;
 END IF;
END
$init$;
