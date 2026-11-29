SELECT pg_advisory_xact_lock(403987027126887941);

CREATE TABLE IF NOT EXISTS arcade_users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email text UNIQUE NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS arcade_email_codes (
    email text PRIMARY KEY,
    request_id uuid NOT NULL,
    code_digest text NOT NULL,
    requested_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts_left smallint NOT NULL,
    consumed_at timestamptz
);

CREATE TABLE IF NOT EXISTS arcade_rate_limits (
    scope text NOT NULL,
    subject text NOT NULL,
    window_start timestamptz NOT NULL,
    hits integer NOT NULL,
    PRIMARY KEY (scope, subject)
);

CREATE TABLE IF NOT EXISTS arcade_sessions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES arcade_users(id) ON DELETE CASCADE,
    access_digest text UNIQUE NOT NULL,
    access_expires_at timestamptz NOT NULL,
    refresh_digest text UNIQUE NOT NULL,
    refresh_expires_at timestamptz NOT NULL
);

ALTER TABLE arcade_sessions
    ADD COLUMN IF NOT EXISTS previous_access_digest text,
    ADD COLUMN IF NOT EXISTS previous_access_expires_at timestamptz;

CREATE INDEX IF NOT EXISTS arcade_sessions_previous_access_idx
    ON arcade_sessions (previous_access_digest) WHERE previous_access_digest IS NOT NULL;
CREATE INDEX IF NOT EXISTS arcade_sessions_user_idx ON arcade_sessions (user_id);
CREATE INDEX IF NOT EXISTS arcade_sessions_expiry_idx ON arcade_sessions (refresh_expires_at);
CREATE INDEX IF NOT EXISTS arcade_email_codes_age_idx ON arcade_email_codes (requested_at);
CREATE INDEX IF NOT EXISTS arcade_rate_limits_age_idx ON arcade_rate_limits (window_start);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'arcade_email_codes'::regclass AND conname = 'arcade_email_attempts_check'
    ) THEN
        ALTER TABLE arcade_email_codes ADD CONSTRAINT arcade_email_attempts_check CHECK (attempts_left >= 0);
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'arcade_rate_limits'::regclass AND conname = 'arcade_rate_hits_check'
    ) THEN
        ALTER TABLE arcade_rate_limits ADD CONSTRAINT arcade_rate_hits_check CHECK (hits > 0);
    END IF;
END
$$;
