-- Once per fresh, dedicated PostgreSQL cluster. Run as the database administrator.
BEGIN;
DO $bootstrap$
BEGIN
 IF current_database() <> 'pyewit'
    OR EXISTS (SELECT FROM pg_namespace WHERE nspname NOT LIKE 'pg\_%'
               AND nspname NOT IN ('information_schema','public'))
    OR EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace)
    OR EXISTS (SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace) THEN
   RAISE EXCEPTION 'Pyewit requires an empty dedicated database for bootstrap';
 END IF;
END
$bootstrap$;
REVOKE ALL ON DATABASE pyewit FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE ROLE pyewit_migrator LOGIN NOINHERIT CREATEROLE;
CREATE ROLE pyewit_app LOGIN NOINHERIT;
CREATE ROLE pyewit_provision LOGIN NOINHERIT;
CREATE ROLE pyewit_scheduler LOGIN NOINHERIT;
GRANT CONNECT, CREATE ON DATABASE pyewit TO pyewit_migrator;
GRANT CONNECT ON DATABASE pyewit TO pyewit_app, pyewit_provision, pyewit_scheduler;
GRANT CONNECT ON DATABASE pyewit TO pyewit_migrator WITH GRANT OPTION;
ALTER DEFAULT PRIVILEGES FOR ROLE pyewit_migrator REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
COMMIT;
