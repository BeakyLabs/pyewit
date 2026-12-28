DO $init$
BEGIN
 IF to_regnamespace('forgia') IS NULL THEN
   CREATE SCHEMA forgia;
   CREATE TABLE forgia.history(version int PRIMARY KEY, checksum text NOT NULL);
 END IF;
END
$init$;
