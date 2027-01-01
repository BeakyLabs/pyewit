SELECT 1 FROM pyewit.installation WHERE compatible
 AND global_version=cardinality($1::text[])
 AND (SELECT min(version)=1 AND max(version)=count(*) FROM pyewit.history)
 AND (SELECT array_agg(checksum ORDER BY version) FROM pyewit.history)=$1
 AND tenant_version=$2
 AND NOT EXISTS (
  SELECT FROM pyewit.directory d
  LEFT JOIN pg_roles r ON r.rolname='pyewit_'||id
  LEFT JOIN pg_namespace n ON n.nspname='org_'||id
  WHERE isolating OR CASE WHEN state='ready' THEN
   suspended OR envelope IS NULL OR NOT r.rolcanlogin OR r.oid IS NULL OR n.oid IS NULL OR NOT has_schema_privilege(r.oid,n.oid,'USAGE')
    OR NOT EXISTS (SELECT FROM pg_class c WHERE c.relnamespace=n.oid AND c.relname='identity' AND has_table_privilege(r.oid,c.oid,'SELECT'))
  WHEN state='failed' THEN r.oid IS NULL OR n.oid IS NULL OR r.rolcanlogin OR has_schema_privilege(r.oid,n.oid,'USAGE')
    OR EXISTS (SELECT FROM pg_stat_activity WHERE usename=r.rolname)
    OR EXISTS (SELECT FROM pg_prepared_xacts WHERE owner=r.rolname)
  ELSE r.oid IS NOT NULL OR n.oid IS NOT NULL END
 )
 AND NOT EXISTS (
  SELECT FROM pg_namespace n WHERE nspname LIKE 'org\_%'
  AND NOT EXISTS (SELECT FROM pyewit.directory WHERE nspname='org_'||id)
 )
