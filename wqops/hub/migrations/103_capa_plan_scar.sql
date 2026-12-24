-- The plan of a corrective action approved before it is carried out, and requests to suppliers (ADR-0068).

create table capa_settings (
    only_one     boolean primary key default true check (only_one),
    approve_plan boolean not null default false,
    contain_days integer check (contain_days between 1 and 60),   -- working days for a supplier's containment
    set_by       text not null,
    set_at       timestamptz not null default now()
);

alter table capas
    add column source     text not null default '',
    add column aware_on   date,
    add column due        date,
    add column team       jsonb not null default '[]',             -- [{name, title, function}]
    add column effect     text not null default '',                -- on regulatory requirements, safety, performance
    add column check_plan jsonb not null default '{}';
alter table capa_actions add column planned text not null default '';   -- the evidence there will be

create table capa_approvals (
    id          bigserial primary key,
    capa_id     bigint not null references capas (id),
    what        text not null check (what in ('plan', 'check')),
    fingerprint text not null,
    email       text not null,
    at          timestamptz not null default now()
);
create index capa_approvals_ref on capa_approvals (capa_id, what, id);
create trigger capa_approvals_append_only before update or delete on capa_approvals
    for each row execute function wqo_append_only();

create table scars (
    id           bigserial primary key,
    name         text not null unique,
    supplier     text not null,
    site         text not null default '',
    contact      text not null default '',
    po_no        text not null default '',
    lots         text not null default '',
    items        jsonb not null default '[]',                      -- [{item, description, defective}]
    issue        text not null default '',
    impact       text not null default '',
    containment  text not null default '',                         -- done here
    due          date,
    first_due    date,                                             -- as first asked; a return does not hide lateness
    contain_due  date,
    contained_on date,                                             -- the supplier's containment answer
    ncr_id       bigint references ncr_records (id),
    capa_id      bigint references capas (id),
    status       text not null default 'draft'
                 check (status in ('draft', 'sent', 'answered', 'accepted', 'closed', 'cancelled')),
    sent_on      date,
    sent_by      text,
    accepted_by  text,
    accepted_at  timestamptz,
    verification text not null default '',
    closed_by    text,
    closed_at    timestamptz,
    cancel_reason text,
    created_by   text not null,
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now(),
    check (status in ('draft', 'cancelled') or (issue <> '' and due is not null and sent_on is not null)),
    check (status not in ('accepted', 'closed') or accepted_by is not null),
    check (status <> 'closed' or (closed_by is not null and verification <> '')),
    check (status <> 'cancelled' or cancel_reason is not null)
);
create table scar_answers (
    id          bigserial primary key,
    scar_id     bigint not null references scars (id),
    answered_on date not null,
    data        jsonb not null,
    entered_by  text not null,
    entered_at  timestamptz not null default now(),
    decision    text check (decision in ('accepted', 'returned')),
    note        text not null default '',
    decided_by  text,
    decided_at  timestamptz,
    check (decision is null or (decided_by is not null and decided_by <> entered_by))
);
create table scar_log (
    id      bigserial primary key,
    scar_id bigint not null references scars (id),
    at      timestamptz not null default now(),
    email   text,
    action  text not null,
    note    text not null default ''
);
create index scar_log_ref on scar_log (scar_id, id);
create trigger scar_log_append_only before update or delete on scar_log
    for each row execute function wqo_append_only();

create function wqo_scar_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'requests to suppliers are kept: cancel it with a reason';
    end if;
    if old.status in ('closed', 'cancelled') then
        raise exception 'request % is %: it cannot change', old.name, old.status;
    end if;
    if (new.name, new.created_by, new.created_at) is distinct from (old.name, old.created_by, old.created_at) then
        raise exception 'request % keeps its number and origin', old.name;
    end if;
    if old.status <> 'draft' and (new.supplier, new.po_no, new.lots, new.items, new.issue, new.impact, new.sent_on,
            new.first_due, new.ncr_id) is distinct from (old.supplier, old.po_no, old.lots, old.items, old.issue,
            old.impact, old.sent_on, old.first_due, old.ncr_id) then
        raise exception 'request % was sent: what it asks is fixed', old.name;
    end if;
    return new;
end $$;
create trigger scars_kept before update or delete on scars for each row execute function wqo_scar_kept();

create function wqo_scar_answer_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' or old.decision is not null
            or (new.scar_id, new.answered_on, new.data, new.entered_by, new.entered_at)
               is distinct from (old.scar_id, old.answered_on, old.data, old.entered_by, old.entered_at) then
        raise exception 'a supplier''s answer is kept as it was entered';
    end if;
    return new;
end $$;
create trigger scar_answers_kept before update or delete on scar_answers
    for each row execute function wqo_scar_answer_kept();
