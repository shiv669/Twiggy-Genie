BEGIN;
CREATE TABLE IF NOT EXISTS order_groups (
 id uuid PRIMARY KEY,
 owner_id uuid NOT NULL REFERENCES users(id),
 city text NOT NULL,
 budget_rupees integer CHECK (budget_rupees BETWEEN 0 AND 100000),
 revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
 status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','checkout','ordered','closed')),
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS order_groups_owner_idx ON order_groups(owner_id,created_at DESC);
CREATE TABLE IF NOT EXISTS order_group_members (
 group_id uuid NOT NULL REFERENCES order_groups(id) ON DELETE CASCADE,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 role text NOT NULL CHECK (role IN ('owner','member')),
 joined_at timestamptz NOT NULL DEFAULT now(),
 left_at timestamptz,
 PRIMARY KEY(group_id,user_id)
);
CREATE INDEX IF NOT EXISTS order_group_members_user_idx ON order_group_members(user_id,group_id) WHERE left_at IS NULL;
CREATE TABLE IF NOT EXISTS order_group_invites (
 id uuid PRIMARY KEY,
 group_id uuid NOT NULL REFERENCES order_groups(id) ON DELETE CASCADE,
 token_hash text NOT NULL UNIQUE,
 created_by uuid NOT NULL REFERENCES users(id),
 expires_at timestamptz NOT NULL,
 revoked_at timestamptz,
 max_uses integer NOT NULL DEFAULT 20 CHECK (max_uses BETWEEN 1 AND 100),
 use_count integer NOT NULL DEFAULT 0 CHECK (use_count >= 0),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS order_group_invites_group_idx ON order_group_invites(group_id);
CREATE TABLE IF NOT EXISTS order_group_items (
 group_id uuid NOT NULL,
 user_id uuid NOT NULL,
 dish_id text NOT NULL REFERENCES dishes(id),
 quantity integer NOT NULL CHECK (quantity BETWEEN 1 AND 20),
 updated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(group_id,user_id,dish_id),
 FOREIGN KEY(group_id,user_id) REFERENCES order_group_members(group_id,user_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS order_group_items_group_idx ON order_group_items(group_id,dish_id);
COMMIT;
