-- Dedicated database. Check effective attributes and all direct ACLs, including PUBLIC.
WITH roles AS (
 SELECT * FROM pg_roles WHERE rolname LIKE 'forgia\_%'
), spaces AS (
 SELECT * FROM pg_namespace WHERE nspname NOT LIKE 'pg\_%' AND nspname <> 'information_schema'
), objects AS (
 SELECT relnamespace AS ns, relowner AS owner, relacl AS acl, relname AS name FROM pg_class
 UNION ALL SELECT relnamespace,relowner,attacl,'column:'||relname||'.'||attname FROM pg_attribute JOIN pg_class ON attrelid=pg_class.oid WHERE attacl IS NOT NULL
 UNION ALL SELECT pronamespace,proowner,coalesce(proacl,acldefault('f',proowner)),proname FROM pg_proc
)
SELECT 1 WHERE current_database()='forgia' AND current_setting('server_version_num')::int >= 170000
 AND current_setting('password_encryption')='scram-sha-256'
 AND has_database_privilege('forgia_migrator',current_database(),'CONNECT WITH GRANT OPTION')
 AND (SELECT count(*) FROM roles WHERE rolname IN ('forgia_app','forgia_migrator','forgia_provision','forgia_scheduler'))=4
 AND NOT EXISTS (
   SELECT FROM roles r WHERE rolsuper OR rolcreatedb OR rolbypassrls OR rolreplication OR rolinherit
   OR (NOT rolcanlogin AND rolname !~ '^forgia_[1-9][0-9]*$') OR rolcreaterole <> (rolname='forgia_migrator')
   OR has_database_privilege(oid,current_database(),'TEMP')
   OR has_database_privilege(oid,current_database(),'CREATE') <> (rolname='forgia_migrator')
   OR NOT has_database_privilege(oid,current_database(),'CONNECT')
   OR EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid AND
     (r.rolname <> 'forgia_migrator' OR inherit_option OR set_option OR pg_get_userbyid(roleid) !~ '^forgia_[1-9][0-9]*$'))
 )
 AND NOT EXISTS (
   SELECT FROM pg_auth_members JOIN roles r ON roleid=r.oid
   WHERE member <> 'forgia_migrator'::regrole OR NOT admin_option OR inherit_option OR set_option
 )
 AND NOT EXISTS (
   SELECT FROM pg_database d, aclexplode(datacl) a WHERE datname=current_database()
   AND grantee<>datdba AND (grantee=0 OR (is_grantable AND grantee<>'forgia_migrator'::regrole))
 )
 AND NOT EXISTS (
   SELECT FROM spaces s WHERE nspname <> 'public' AND
     (nspowner <> 'forgia_migrator'::regrole OR (nspname <> 'forgia' AND nspname !~ '^org_[1-9][0-9]*$'))
 )
 AND NOT EXISTS (
   SELECT FROM spaces s, aclexplode(nspacl) a WHERE grantee <> nspowner AND
    (is_grantable OR privilege_type <> 'USAGE' OR
     CASE WHEN nspname='forgia' THEN grantee NOT IN ('forgia_app'::regrole,'forgia_provision'::regrole)
          WHEN nspname='public' THEN true
          ELSE pg_get_userbyid(grantee) <> 'forgia_'||substring(nspname FROM 5) END)
 )
 AND NOT EXISTS (
   SELECT FROM objects JOIN spaces ON ns=oid WHERE nspname='public' OR owner <> nspowner
 )
 AND NOT EXISTS (
   SELECT FROM objects JOIN spaces ON ns=oid, aclexplode(acl) a WHERE grantee <> owner AND
    (is_grantable OR NOT (
     (nspname='forgia' AND (
       (grantee='forgia_app'::regrole AND privilege_type='SELECT' AND name IN ('installation','history','directory')) OR
       (grantee='forgia_provision'::regrole AND ((name='activate' AND privilege_type='EXECUTE') OR
        (name='column:organizations.id' AND privilege_type='INSERT')))
     )) OR
     (nspname LIKE 'org\_%' AND pg_get_userbyid(grantee)='forgia_'||substring(nspname FROM 5)
       AND name <> 'history' AND name NOT LIKE 'column:%'
       AND (privilege_type='SELECT' OR (name <> 'identity' AND privilege_type IN ('INSERT','UPDATE','DELETE'))))
    ))
 )
 AND NOT EXISTS (
   SELECT FROM pg_default_acl d, aclexplode(defaclacl) a
   WHERE defaclrole='forgia_migrator'::regrole AND grantee<>defaclrole
 )
