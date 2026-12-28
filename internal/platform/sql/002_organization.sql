ALTER TABLE identity ADD COLUMN created_at timestamptz NOT NULL DEFAULT transaction_timestamp();
