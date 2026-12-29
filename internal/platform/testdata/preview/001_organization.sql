CREATE TABLE identity (
 singleton boolean PRIMARY KEY CHECK(singleton),
 organization_id bigint NOT NULL CHECK(organization_id > 0)
);
INSERT INTO identity VALUES (true, substring(current_schema FROM 5)::bigint);
