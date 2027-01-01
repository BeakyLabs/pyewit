-- A session starting before the fence holds a virtual transaction until
-- publication in pg_stat_activity. Wait for unpublished backends first.
-- The temporary membership below must never be committed.
BEGIN;
SET LOCAL statement_timeout='5s';
DO $drain$
DECLARE
 account name := 'pyewit_%d';
 worker integer;
BEGIN
 LOOP
   PERFORM pg_stat_clear_snapshot();
   EXIT WHEN NOT EXISTS (
     SELECT FROM pg_locks l WHERE locktype='virtualxid' AND granted
       AND pid IS NOT NULL AND NOT EXISTS (SELECT FROM pg_stat_activity a WHERE a.pid=l.pid)
   );
   PERFORM pg_sleep(0.02);
 END LOOP;
 PERFORM pg_stat_clear_snapshot();
 IF EXISTS (SELECT FROM pg_roles WHERE rolname=account AND rolcanlogin) THEN
   RAISE EXCEPTION 'login fence lost';
 END IF;
 IF EXISTS (SELECT FROM pg_stat_activity WHERE usename=account) THEN
   PERFORM pg_sleep(0.05);
   EXECUTE format('GRANT %%I TO pyewit_migrator WITH INHERIT TRUE, SET FALSE',account);
   PERFORM pg_stat_clear_snapshot();
   FOR worker IN SELECT pid FROM pg_stat_activity WHERE usename=account LOOP
     IF NOT pg_terminate_backend(worker,1500) THEN
       RAISE EXCEPTION 'could not confirm termination';
     END IF;
   END LOOP;
 END IF;
END
$drain$;
ROLLBACK;

-- A new transaction and fresh snapshots. Never decide the outcome of 2PC.
DO $confirm$
DECLARE account name := 'pyewit_%[1]d';
BEGIN
 IF EXISTS (SELECT FROM pg_stat_activity WHERE usename=account)
    OR EXISTS (SELECT FROM pg_prepared_xacts WHERE owner=account)
    OR EXISTS (SELECT FROM pg_roles WHERE rolname=account AND rolcanlogin)
 THEN RAISE EXCEPTION 'isolation uncertain'; END IF;
 UPDATE pyewit.organizations SET isolating=false WHERE id=%[1]d AND isolating;
 IF NOT FOUND THEN RAISE EXCEPTION 'missing fence'; END IF;
END
$confirm$;
