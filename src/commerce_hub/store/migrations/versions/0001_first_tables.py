"""Conversations, the queue, orders waiting for a yes, the search index and the exchange with 1C."""

from alembic import op

revision = "0001"
down_revision = None

EXTENSIONS = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
"""

CONVERSATIONS = """
-- One row per customer and channel. Whoever changes a conversation or writes into it locks its row
-- first, so messages of one conversation get their numbers in the order in which they are stored.
CREATE TABLE conversations (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    channel text NOT NULL
        CONSTRAINT conversations_known_channel
        CHECK (channel IN ('web', 'telegram', 'instagram', 'messenger')),
    chat_id text NOT NULL,
    customer_name text,
    customer_phone text,
    handler text NOT NULL DEFAULT 'assistant'
        CONSTRAINT conversations_known_handler
        CHECK (handler IN ('assistant', 'waiting', 'operator', 'closed')),
    -- Grows with every change of the handler. Odoo ignores what is older than what it has.
    revision bigint NOT NULL DEFAULT 1,
    handoff_reason text,
    handoff_summary text,
    handoff_at timestamptz,
    episode_started_at timestamptz NOT NULL,
    -- What the customer has to hear before the assistant's next answer. NULL: nothing.
    greeting text DEFAULT 'introduction'
        CONSTRAINT conversations_known_greeting
        CHECK (greeting IN ('introduction', 'back_from_a_person')),
    last_customer_seq bigint,
    answered_seq bigint NOT NULL DEFAULT 0,
    last_customer_at timestamptz,
    changed bigint NOT NULL DEFAULT 1,
    mirrored bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT conversations_one_per_chat UNIQUE (channel, chat_id),
    CONSTRAINT conversations_handoff_has_a_reason
        CHECK ((handoff_reason IS NULL) = (handoff_at IS NULL)),
    CONSTRAINT conversations_waiting_was_handed_over
        CHECK (handler <> 'waiting' OR handoff_at IS NOT NULL)
);
CREATE INDEX conversations_by_last_message ON conversations (last_customer_at);

CREATE TABLE messages (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    seq bigint GENERATED ALWAYS AS IDENTITY,
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    author text NOT NULL
        CONSTRAINT messages_known_author CHECK (author IN ('customer', 'assistant', 'operator')),
    text text NOT NULL
        CONSTRAINT messages_text_is_not_empty_or_huge CHECK (length(text) BETWEEN 1 AND 4096),
    buttons jsonb NOT NULL DEFAULT '[]',
    delivery text NOT NULL
        CONSTRAINT messages_known_delivery
        CHECK (delivery IN ('received', 'queued', 'sent', 'failed')),
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    changed bigint NOT NULL DEFAULT 1,
    mirrored bigint NOT NULL DEFAULT 0,
    CONSTRAINT messages_received_from_the_customer_only
        CHECK ((delivery = 'received') = (author = 'customer')),
    CONSTRAINT messages_error_when_failed CHECK ((delivery = 'failed') = (error IS NOT NULL))
);
CREATE UNIQUE INDEX messages_in_order ON messages (conversation_id, seq);
CREATE INDEX messages_to_mirror ON messages (conversation_id, seq) WHERE mirrored < changed;
CREATE INDEX messages_to_send ON messages (conversation_id, seq) WHERE delivery = 'queued';

-- Every messenger repeats a webhook that it did not get an answer to.
CREATE TABLE inbound_events (
    source text NOT NULL,
    event_id text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT inbound_events_once PRIMARY KEY (source, event_id)
);
CREATE INDEX inbound_events_by_age ON inbound_events (received_at);
"""

QUEUE = """
-- Work to do after the transaction that asked for it. A finished job is deleted, a job that failed
-- for good stays until somebody has looked at it.
CREATE TABLE jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,
    lane text NOT NULL,  -- jobs of one lane run one by one, in the order of their ids
    key text,  -- at most one job with this key waits: it will do the work for the others
    payload jsonb NOT NULL DEFAULT '{}',
    state text NOT NULL DEFAULT 'queued'
        CONSTRAINT jobs_known_state CHECK (state IN ('queued', 'running', 'failed')),
    attempts integer NOT NULL DEFAULT 0
        CONSTRAINT jobs_attempts_not_negative CHECK (attempts >= 0),
    run_at timestamptz NOT NULL DEFAULT now(),
    locked_until timestamptz,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT jobs_locked_while_running CHECK ((state = 'running') = (locked_until IS NOT NULL)),
    CONSTRAINT jobs_error_when_failed CHECK (state <> 'failed' OR error IS NOT NULL)
);
CREATE UNIQUE INDEX jobs_one_queued_per_key ON jobs (key) WHERE state = 'queued';
CREATE UNIQUE INDEX jobs_one_running_per_lane ON jobs (lane) WHERE state = 'running';
CREATE INDEX jobs_due ON jobs (run_at, id) WHERE state = 'queued';
CREATE INDEX jobs_waiting_in_lane ON jobs (lane, id) WHERE state = 'queued';
"""

ORDERS = """
-- What the assistant offered and what became of it. The body is what the customer saw, word for
-- word, and never changes.
CREATE TABLE proposals (
    id uuid PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    body jsonb NOT NULL,
    state text NOT NULL DEFAULT 'offered'
        CONSTRAINT proposals_known_state
        CHECK (state IN ('offered', 'withdrawn', 'confirmed', 'placed', 'failed')),
    order_number text,
    created_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz,
    CONSTRAINT proposals_number_when_placed CHECK ((state = 'placed') = (order_number IS NOT NULL)),
    CONSTRAINT proposals_confirmed_before_placed
        CHECK (state NOT IN ('confirmed', 'placed', 'failed') OR confirmed_at IS NOT NULL)
);
CREATE UNIQUE INDEX proposals_one_offered_per_conversation
    ON proposals (conversation_id) WHERE state = 'offered';
CREATE INDEX proposals_of_conversation ON proposals (conversation_id, created_at);
"""

TRACES = """
-- One row per answer of the assistant, with personal data masked: what it looked up, what it said,
-- what it cost.
CREATE TABLE turns (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    outcome text NOT NULL
        CONSTRAINT turns_known_outcome
        CHECK (outcome IN ('replied', 'proposed', 'handed_over', 'superseded', 'failed')),
    prompt_version text NOT NULL,
    model text NOT NULL,
    steps jsonb NOT NULL,
    input_tokens integer NOT NULL,
    cached_tokens integer NOT NULL,
    output_tokens integer NOT NULL,
    cost_usd numeric(12, 6) NOT NULL,
    duration_ms integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT turns_counts_not_negative CHECK (
        least(input_tokens, cached_tokens, output_tokens, duration_ms) >= 0 AND cost_usd >= 0
    )
);
CREATE INDEX turns_by_time ON turns (created_at);
CREATE INDEX turns_of_conversation ON turns (conversation_id, created_at);
"""

INDEX = """
-- A copy of the catalogue and the articles for searching. The back office owns both, so these
-- tables can be emptied and filled again at any time.
CREATE TABLE products (
    sku text PRIMARY KEY,
    product_group text NOT NULL,
    name text NOT NULL,
    category text NOT NULL,
    description text NOT NULL,
    attributes jsonb NOT NULL,
    active boolean NOT NULL,
    lemmas tsvector NOT NULL,
    embedding vector(768),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX products_of_group ON products (product_group);
CREATE INDEX products_by_words ON products USING gin (lemmas);
CREATE INDEX products_by_similar_name ON products USING gin (lower(name) gin_trgm_ops);

CREATE TABLE articles (
    id text PRIMARY KEY,
    title text NOT NULL,
    topic text NOT NULL,
    text text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE article_sections (
    article_id text NOT NULL REFERENCES articles ON DELETE CASCADE,
    position integer NOT NULL,
    heading text NOT NULL,
    text text NOT NULL,
    lemmas tsvector NOT NULL,
    embedding vector(768),
    CONSTRAINT article_sections_in_order PRIMARY KEY (article_id, position)
);
CREATE INDEX article_sections_by_words ON article_sections USING gin (lemmas);

-- How far a copy or a poll has got.
CREATE TABLE cursors (
    name text PRIMARY KEY,
    value text NOT NULL,
    moved_at timestamptz NOT NULL DEFAULT now()
);
"""

EXCHANGE = """
-- Files that 1C sends, piece by piece. They wait here and not on a disk, because the next request
-- may reach another process.
CREATE TABLE exchange_files (
    id uuid PRIMARY KEY DEFAULT uuidv7(),
    session text NOT NULL,
    name text NOT NULL,
    state text NOT NULL DEFAULT 'uploading'
        CONSTRAINT exchange_files_known_state
        CHECK (state IN ('uploading', 'queued', 'done', 'failed')),
    size bigint NOT NULL DEFAULT 0,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT exchange_files_one_per_name UNIQUE (session, name),
    CONSTRAINT exchange_files_error_when_failed CHECK ((state = 'failed') = (error IS NOT NULL))
);
CREATE INDEX exchange_files_by_age ON exchange_files (created_at);
CREATE TABLE exchange_chunks (
    file_id uuid NOT NULL REFERENCES exchange_files ON DELETE CASCADE,
    position integer NOT NULL,
    content bytea NOT NULL,
    CONSTRAINT exchange_chunks_in_order PRIMARY KEY (file_id, position)
);
"""


def upgrade() -> None:
    for part in (EXTENSIONS, CONVERSATIONS, QUEUE, ORDERS, TRACES, INDEX, EXCHANGE):
        op.execute(part)


def downgrade() -> None:
    op.execute(
        "DROP TABLE exchange_chunks, exchange_files, cursors, article_sections, articles, products,"
        " turns, proposals, jobs, inbound_events, messages, conversations"
    )
