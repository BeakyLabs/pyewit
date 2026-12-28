ALTER TABLE organizations
 ADD COLUMN isolating boolean NOT NULL DEFAULT false,
 ADD COLUMN reactivate boolean NOT NULL DEFAULT false;
CREATE OR REPLACE VIEW directory AS
 SELECT id,state,CASE WHEN state='ready' THEN secret END AS credential,isolating
 FROM organizations WHERE (SELECT compatible FROM installation);
