IF legacy_holds IS NOT NULL THEN
 UPDATE organizations
 SET suspended = id=ANY(legacy_holds), reactivate = reactivate OR id=ANY(legacy_resume)
 WHERE id=ANY(legacy_holds) OR id=ANY(legacy_resume);
ELSE
 -- Already converted by 004. Even a ready login may have lost a hold.
 -- Fence every existing login before the checkpoint. The normal drain
 -- must confirm isolation before any organization can be published.
 DECLARE item record;
 BEGIN
  FOR item IN
   UPDATE organizations SET suspended=true, state='failed', isolating=true,
    reactivate=reactivate OR (SELECT rolcanlogin FROM pg_roles WHERE rolname='forgia_'||id)
   WHERE state IN ('ready','failed') RETURNING id
  LOOP
   EXECUTE format('ALTER ROLE forgia_%s NOLOGIN',item.id);
   EXECUTE format('REVOKE ALL ON SCHEMA org_%s FROM forgia_%s',item.id,item.id);
  END LOOP;
 END;
END IF;
