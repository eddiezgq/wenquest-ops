-- ADR-0041 step 41a: event webhooks. Besides other systems reading events in order (GET /events), the owner may
-- register a receiver that WenQuest Ops calls when events happen. Off unless registered. Each call is signed with the
-- receiver's own secret (HMAC-SHA256), retried with growing waits when it fails, and can be sent again (replayed).
-- Events go to one receiver in order: a later event waits while an earlier one is still being retried.

create table webhooks (
    id           bigserial primary key,
    name         text not null check (name <> ''),
    url          text not null check (url ~ '^https?://[^/\s]+'),
    kinds        text[] not null default '{}',      -- event kinds or prefixes ("ncr.", "incoming_lot.released"); empty: all
    secret       text not null,                     -- signs each call; kept here, in the company's own database
    cursor       bigint not null default 0,         -- the last event queued for it
    active       boolean not null default true,
    created_by   text not null,
    created_at   timestamptz not null default now(),
    revoked_by   text,
    revoked_at   timestamptz,
    check ((revoked_by is null) = (revoked_at is null)),
    check (revoked_at is null or not active)
);
create unique index webhooks_name on webhooks (lower(name)) where revoked_at is null;

create or replace function wqo_webhook_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'webhooks are kept: revoke it';
    end if;
    if (new.name, new.url, new.kinds, new.secret, new.created_by, new.created_at)
            is distinct from (old.name, old.url, old.kinds, old.secret, old.created_by, old.created_at) then
        raise exception 'webhook % cannot change: revoke it and register a new one', old.id;
    end if;
    if old.revoked_at is not null and (new.active or new.revoked_at is distinct from old.revoked_at) then
        raise exception 'webhook % is revoked', old.id;
    end if;
    return new;
end $$;
create trigger webhooks_kept before update or delete on webhooks
    for each row execute function wqo_webhook_kept();

create table webhook_queue (
    id            bigserial primary key,
    webhook_id    bigint not null references webhooks (id),
    event_id      bigint not null references hub_events (id),
    state         text not null default 'pending' check (state in ('pending', 'delivered', 'gave_up')),
    attempts      integer not null default 0,
    next_at       timestamptz not null default 'epoch',   -- due at once
    last_status   integer,
    last_error    text not null default '',
    delivered_at  timestamptz,
    unique (webhook_id, event_id)
);
create index webhook_queue_due on webhook_queue (webhook_id, state, event_id);

create table webhook_attempts (
    id         bigserial primary key,
    queue_id   bigint not null references webhook_queue (id),
    at         timestamptz not null default now(),
    status     integer,                           -- the receiver's HTTP status; null when it could not be reached
    error      text not null default '',
    ms         integer not null default 0,
    by_person  text                               -- a replay a person asked for
);
create index webhook_attempts_queue on webhook_attempts (queue_id, id);
create trigger webhook_attempts_append_only before update or delete on webhook_attempts
    for each row execute function wqo_append_only();

create table webhook_log (
    id          bigserial primary key,
    webhook_id  bigint not null references webhooks (id),
    at          timestamptz not null default now(),
    email       text not null,
    action      text not null,
    note        text not null default ''
);
create trigger webhook_log_append_only before update or delete on webhook_log
    for each row execute function wqo_append_only();
