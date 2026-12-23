CREATE TABLE genie_preference_settings (
 user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 enabled boolean NOT NULL DEFAULT true,
 reset_at timestamptz,
 updated_at timestamptz NOT NULL DEFAULT now()
);
