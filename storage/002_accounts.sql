BEGIN;
CREATE TABLE accounts (
    id uuid PRIMARY KEY,
    username text UNIQUE NOT NULL,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES accounts ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
ALTER TABLE runs ADD COLUMN user_id uuid REFERENCES accounts;
ALTER TABLE requests ADD COLUMN user_id uuid REFERENCES accounts;
INSERT INTO accounts (id, username, password_hash)
SELECT '00000000-0000-0000-0000-000000000000', '!legacy', 'disabled'
WHERE EXISTS (SELECT FROM runs) OR EXISTS (SELECT FROM requests);
UPDATE runs SET user_id='00000000-0000-0000-0000-000000000000';
UPDATE requests SET user_id='00000000-0000-0000-0000-000000000000';
ALTER TABLE runs ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE requests ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE requests DROP CONSTRAINT requests_pkey;
ALTER TABLE requests ADD PRIMARY KEY (user_id, key);
CREATE INDEX runs_owner ON runs(user_id);
COMMIT;
