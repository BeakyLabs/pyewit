SELECT 1 FROM forgia.installation WHERE compatible
 AND (SELECT array_agg(checksum ORDER BY version) FROM forgia.history)=$1
 AND tenant_version=$2
 AND NOT EXISTS (
  SELECT FROM forgia.directory d
  LEFT JOIN pg_roles r ON r.rolname='forgia_'||id
  LEFT JOIN pg_namespace n ON n.nspname='org_'||id
  WHERE CASE WHEN state='ready' THEN
   credential IS NULL OR NOT r.rolcanlogin OR r.oid IS NULL OR n.oid IS NULL OR NOT has_schema_privilege(r.oid,n.oid,'USAGE')
  WHEN state='failed' THEN has_schema_privilege(r.oid,n.oid,'USAGE')
  ELSE r.oid IS NOT NULL OR n.oid IS NOT NULL END
 )
 AND NOT EXISTS (
  SELECT FROM pg_namespace n WHERE nspname LIKE 'org\_%'
  AND NOT EXISTS (SELECT FROM forgia.directory WHERE nspname='org_'||id)
 )
