-- Once per fresh, dedicated PostgreSQL cluster. Run as the database administrator.
BEGIN;
REVOKE ALL ON DATABASE forgia FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE ROLE forgia_migrator LOGIN NOINHERIT CREATEROLE;
CREATE ROLE forgia_app LOGIN NOINHERIT;
CREATE ROLE forgia_provision LOGIN NOINHERIT;
CREATE ROLE forgia_scheduler LOGIN NOINHERIT;
GRANT CONNECT, CREATE ON DATABASE forgia TO forgia_migrator;
GRANT CONNECT ON DATABASE forgia TO forgia_app, forgia_provision, forgia_scheduler;
GRANT CONNECT ON DATABASE forgia TO forgia_migrator WITH GRANT OPTION;
ALTER DEFAULT PRIVILEGES FOR ROLE forgia_migrator REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
COMMIT;
