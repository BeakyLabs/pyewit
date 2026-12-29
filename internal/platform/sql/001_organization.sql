CREATE TABLE identity (
 singleton boolean PRIMARY KEY CHECK(singleton),
 organization_id bigint NOT NULL CHECK(organization_id > 0),
 created_at timestamptz NOT NULL DEFAULT transaction_timestamp()
);
INSERT INTO identity(singleton,organization_id) VALUES (true, substring(current_schema FROM 5)::bigint);
