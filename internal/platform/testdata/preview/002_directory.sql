CREATE VIEW directory AS
 SELECT id, state, CASE WHEN state = 'ready' THEN secret END AS credential
 FROM organizations WHERE (SELECT compatible FROM installation);
GRANT SELECT ON directory, installation, history TO forgia_app;
