-- Document change requests (ADR-0048): why controlled documents change, approved before a new revision is made or a
-- document is made obsolete. One request can hold several documents. Required only where a company says so.
create table doc_request_rule (
    id       bigserial primary key,
    at       timestamptz not null default now(),
    email    text not null,
    required boolean not null,
    reason   text not null check (reason <> '')
);
create trigger doc_request_rule_append_only before update or delete on doc_request_rule
    for each row execute function wqo_append_only();

create table doc_requests (
    id           bigserial primary key,
    name         text not null unique,
    title        text not null check (title <> ''),
    requester    text not null,
    change_id    bigint references changes (id),            -- the change of the process or system behind it
    status       text not null default 'draft' check (status in ('draft', 'submitted', 'approved', 'closed', 'cancelled')),
    created_at   timestamptz not null default now(),
    submitted_at timestamptz,
    approved_by  text,
    approved_at  timestamptz,
    closed_by    text,
    closed_at    timestamptz,
    note         text not null default '',                  -- why it was sent back or cancelled
    check (status not in ('approved', 'closed') or (approved_by is not null and approved_at is not null
           and approved_by <> requester)),
    check (status <> 'closed' or (closed_by is not null and closed_at is not null)),
    check (status <> 'cancelled' or note <> '')
);
create table doc_request_items (
    id             bigserial primary key,
    request_id     bigint not null references doc_requests (id),
    document_id    bigint not null references documents (id),        -- the document in effect it changes
    kind           text not null check (kind in ('title', 'revision', 'obsolete')),
    reason         text not null default '',
    summary        text not null default '',
    training       text check (training in ('yes', 'no')),           -- whether people must read the new revision
    process_impact text check (process_impact in ('yes', 'no')),     -- yes: a change of the process is behind it
    revision_id    bigint references documents (id),                 -- the new revision made under it
    unique (request_id, document_id)
);
-- what was approved stays; only the revision made under an item is written afterwards, once
create function wqo_doc_request_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'document change requests are kept';
    end if;
    if old.status in ('closed', 'cancelled') or (old.status = 'approved' and
       (new.status not in ('approved', 'closed', 'cancelled') or
        (new.name, new.title, new.requester, new.change_id, new.approved_by, new.approved_at) is distinct from
        (old.name, old.title, old.requester, old.change_id, old.approved_by, old.approved_at))) then
        raise exception 'an approved document change request stays as it is';
    end if;
    return new;
end $$;
create trigger doc_requests_kept before update or delete on doc_requests
    for each row execute function wqo_doc_request_kept();
create function wqo_doc_request_item_kept() returns trigger language plpgsql as $$
declare st text;
begin
    select status into st from doc_requests where id = coalesce(old.request_id, new.request_id);
    if st = 'draft' then
        return coalesce(new, old);
    end if;
    if tg_op = 'UPDATE' and st = 'approved' and old.revision_id is null and
       (new.request_id, new.document_id, new.kind, new.reason, new.summary, new.training, new.process_impact)
       is not distinct from
       (old.request_id, old.document_id, old.kind, old.reason, old.summary, old.training, old.process_impact) then
        return new;
    end if;
    raise exception 'the documents of a request that was sent for approval stay as they are';
end $$;
create trigger doc_request_items_kept before insert or update or delete on doc_request_items
    for each row execute function wqo_doc_request_item_kept();
