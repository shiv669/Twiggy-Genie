CREATE TABLE genie_conversations (
 id uuid PRIMARY KEY,
 user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 title text NOT NULL DEFAULT 'New conversation',
 revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
 ledger jsonb NOT NULL DEFAULT '{}'::jsonb,
 profile_revision bigint NOT NULL,
 busy_turn_id uuid,
 lease_until timestamptz,
 pending_review jsonb,
 last_order jsonb,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(id,user_id)
);
CREATE INDEX genie_conversations_user_idx ON genie_conversations(user_id,updated_at DESC);
CREATE TABLE genie_turns (
 id uuid PRIMARY KEY,
 conversation_id uuid NOT NULL,
 user_id uuid NOT NULL,
 request_key text NOT NULL,
 status text NOT NULL CHECK (status IN ('running','completed','failed','interrupted')),
 user_message text NOT NULL CHECK (length(user_message) BETWEEN 1 AND 2000),
 outcome jsonb,
 started_at timestamptz NOT NULL DEFAULT now(),
 finished_at timestamptz,
 FOREIGN KEY(conversation_id,user_id) REFERENCES genie_conversations(id,user_id) ON DELETE CASCADE,
 UNIQUE(conversation_id,request_key)
);
CREATE INDEX genie_turns_conversation_idx ON genie_turns(conversation_id,started_at DESC);
CREATE TABLE genie_messages (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 conversation_id uuid NOT NULL REFERENCES genie_conversations(id) ON DELETE CASCADE,
 turn_id uuid REFERENCES genie_turns(id) ON DELETE SET NULL,
 role text NOT NULL CHECK (role IN ('user','assistant')),
 content text NOT NULL CHECK (length(content) <= 4000),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX genie_messages_conversation_idx ON genie_messages(conversation_id,id);
CREATE TABLE genie_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 conversation_id uuid NOT NULL REFERENCES genie_conversations(id) ON DELETE CASCADE,
 turn_id uuid NOT NULL REFERENCES genie_turns(id) ON DELETE CASCADE,
 event_type text NOT NULL,
 payload jsonb NOT NULL DEFAULT '{}'::jsonb,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX genie_events_turn_idx ON genie_events(turn_id,id);
CREATE TABLE genie_consents (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 conversation_id uuid NOT NULL,
 user_id uuid NOT NULL,
 review_id uuid NOT NULL,
 level text NOT NULL CHECK (level IN ('ordinary','high_value')),
 cart_revision bigint NOT NULL,
 total_rupees integer NOT NULL CHECK (total_rupees >= 0),
 created_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(conversation_id,user_id) REFERENCES genie_conversations(id,user_id) ON DELETE CASCADE,
 UNIQUE(conversation_id,review_id,level)
);
