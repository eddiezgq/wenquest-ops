-- QuickBooks Online (ADR-0035): one connection per hub, made by the owner through Intuit's OAuth. The tokens are kept
-- encrypted with a key derived from the app's client secret (environment only), so the database alone does not open
-- them. Customers, vendors and items come in one way; invoices and bills go out when a person confirms; payment
-- status comes back. Every call is logged; QuickBooks wins a conflict and the conflict is recorded.
create table qbo_connection (
    id              integer primary key default 1 check (id = 1),
    realm_id        text not null,
    env             text not null check (env in ('sandbox', 'production')),
    tokens          text not null,                 -- encrypted
    access_expires  timestamptz not null,
    connected_by    text not null,
    connected_at    timestamptz not null default now()
);

create table qbo_states (
    state       text primary key,
    email       text not null,
    created_at  timestamptz not null default now()
);

create table qbo_links (
    id           bigserial primary key,
    kind         text not null check (kind in ('Customer', 'Vendor', 'Item', 'Invoice', 'Bill')),
    qbo_id       text not null,
    local_key    text not null,                    -- the ERPNext / hub name
    sync_token   text,
    qbo_updated  text,
    snapshot     jsonb not null default '{}',      -- what was written locally from QuickBooks last time
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now(),
    unique (kind, qbo_id),
    unique (kind, local_key)
);

create table qbo_pushes (
    id           bigserial primary key,
    doctype      text not null check (doctype in ('Sales Invoice', 'Purchase Invoice')),
    name         text not null,
    status       text not null default 'failed' check (status in ('sent', 'failed')),
    qbo_id       text,
    total        numeric,
    error        text not null default '',
    pushed_by    text not null,
    at           timestamptz not null default now(),
    balance      numeric,
    pay_status   text check (pay_status in ('paid', 'partly paid', 'unpaid')),
    qbo_total    numeric,
    checked_at   timestamptz
);
create unique index qbo_pushes_sent on qbo_pushes (doctype, name) where status = 'sent';

create table qbo_conflicts (
    id           bigserial primary key,
    kind         text not null,
    local_key    text not null,
    qbo_id       text not null,
    field        text not null,
    local_value  text,
    qbo_value    text,
    note         text not null default '',
    at           timestamptz not null default now()
);

create table qbo_log (
    id      bigserial primary key,
    at      timestamptz not null default now(),
    email   text,
    action  text not null,
    ok      boolean not null,
    detail  text not null default ''
);

create trigger qbo_log_append_only before update or delete on qbo_log
    for each row execute function wqo_append_only();
create trigger qbo_conflicts_append_only before update or delete on qbo_conflicts
    for each row execute function wqo_append_only();
