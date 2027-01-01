-- Dedicated database. Check effective attributes and all direct ACLs, including PUBLIC.
WITH roles AS (
 SELECT * FROM pg_roles WHERE rolname LIKE 'pyewit\_%'
), spaces AS (
 SELECT * FROM pg_namespace WHERE nspname NOT LIKE 'pg\_%' AND nspname <> 'information_schema'
), objects AS (
 SELECT relnamespace AS ns, relowner AS owner, relacl AS acl, relname AS name FROM pg_class
 UNION ALL SELECT relnamespace,relowner,attacl,'column:'||relname||'.'||attname FROM pg_attribute JOIN pg_class ON attrelid=pg_class.oid WHERE attacl IS NOT NULL
 UNION ALL SELECT pronamespace,proowner,coalesce(proacl,acldefault('f',proowner)),proname FROM pg_proc
)
SELECT 1 WHERE current_database()='pyewit' AND current_setting('server_version_num')::int >= 170000
 AND current_setting('password_encryption')='scram-sha-256'
 AND has_database_privilege('pyewit_migrator',current_database(),'CONNECT WITH GRANT OPTION')
 AND (SELECT count(*) FROM roles WHERE rolname IN ('pyewit_app','pyewit_migrator','pyewit_provision','pyewit_scheduler'))=4
 AND NOT EXISTS (
   SELECT FROM roles r WHERE rolsuper OR rolcreatedb OR rolbypassrls OR rolreplication OR rolinherit
   OR (NOT rolcanlogin AND rolname !~ '^pyewit_[1-9][0-9]*$') OR rolcreaterole <> (rolname='pyewit_migrator')
   OR has_database_privilege(oid,current_database(),'TEMP')
   OR has_database_privilege(oid,current_database(),'CREATE') <> (rolname='pyewit_migrator')
   OR NOT has_database_privilege(oid,current_database(),'CONNECT')
   OR EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid AND
     (r.rolname <> 'pyewit_migrator' OR inherit_option OR set_option OR pg_get_userbyid(roleid) !~ '^pyewit_[1-9][0-9]*$'))
 )
 AND NOT EXISTS (
   SELECT FROM pg_auth_members JOIN roles r ON roleid=r.oid
   WHERE member <> 'pyewit_migrator'::regrole OR NOT admin_option OR inherit_option OR set_option
 )
 AND NOT EXISTS (
   SELECT FROM pg_database d, aclexplode(datacl) a WHERE datname=current_database()
   AND grantee<>datdba AND (grantee=0 OR (is_grantable AND grantee<>'pyewit_migrator'::regrole))
 )
 AND NOT EXISTS (
   SELECT FROM spaces s WHERE nspname <> 'public' AND
     (nspowner <> 'pyewit_migrator'::regrole OR (nspname <> 'pyewit' AND nspname !~ '^org_[1-9][0-9]*$'))
 )
 AND NOT EXISTS (
   SELECT FROM spaces s, aclexplode(nspacl) a WHERE grantee <> nspowner AND
    (is_grantable OR privilege_type <> 'USAGE' OR
     CASE WHEN nspname='pyewit' THEN grantee NOT IN ('pyewit_app'::regrole,'pyewit_provision'::regrole)
          WHEN nspname='public' THEN true
          ELSE pg_get_userbyid(grantee) <> 'pyewit_'||substring(nspname FROM 5) END)
 )
 AND NOT EXISTS (
   SELECT FROM objects JOIN spaces ON ns=oid WHERE nspname='public' OR owner <> nspowner
 )
 AND NOT EXISTS (
   SELECT FROM objects JOIN spaces ON ns=oid, aclexplode(acl) a WHERE grantee <> owner AND
    (is_grantable OR NOT (
     (nspname='pyewit' AND (
       (grantee='pyewit_app'::regrole AND privilege_type='SELECT' AND name IN ('installation','history','directory')) OR
       (grantee='pyewit_provision'::regrole AND ((name='activate' AND privilege_type='EXECUTE') OR
        (name='column:organizations.id' AND privilege_type='INSERT')))
     )) OR
     (nspname LIKE 'org\_%' AND pg_get_userbyid(grantee)='pyewit_'||substring(nspname FROM 5)
       AND name <> 'history' AND name NOT LIKE 'column:%'
       AND (privilege_type='SELECT' OR (name <> 'identity' AND privilege_type IN ('INSERT','UPDATE','DELETE'))))
    ))
 )
 AND NOT EXISTS (
   SELECT FROM pg_default_acl d, aclexplode(defaclacl) a
   WHERE defaclrole='pyewit_migrator'::regrole AND grantee<>defaclrole
 )
