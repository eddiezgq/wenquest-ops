-- Retained samples with a retention period, approved removals and periodic checks (ADR-0069).

create table sample_settings (
    only_one      boolean primary key default true check (only_one),
    min_years     integer check (min_years between 0 and 50),       -- kept at least this long
    after_expiry  integer check (after_expiry between 0 and 50),    -- and this long after the expiry date
    check_months  integer check (check_months between 1 and 60),
    quantities    jsonb not null default '[]',                      -- [{name, items, qty}]
    set_by        text not null,
    set_at        timestamptz not null default now(),
    check ((min_years is null) = (after_expiry is null))
);

create table samples (
    id            bigserial primary key,
    name          text not null unique,
    item_code     text not null,
    description   text not null default '',
    lot_no        text not null,
    po_no         text not null default '',
    supplier      text not null default '',
    received_on   date,
    retained_on   date not null,
    qty           integer not null check (qty >= 1),
    few_reason    text not null default '',                         -- why fewer than the company asks for
    place         text not null,
    conditions    text not null default '',
    conditions_ok boolean,                                          -- null: not said
    expires_on    date,
    no_expiry     boolean not null default false,
    keep_until    date,                                             -- null: not known
    extended      text not null default '',                         -- why it is kept longer
    note          text not null default '',
    inspection_id bigint references iqc_inspections (id),
    created_by    text not null,
    created_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now(),
    check (not (no_expiry and expires_on is not null))
);
create index samples_lot on samples (lower(btrim(lot_no)));

create table sample_moves (
    id          bigserial primary key,
    sample_id   bigint not null references samples (id),
    kind        text not null check (kind in ('use', 'dispose')),
    qty         integer not null check (qty >= 1),
    reason      text not null check (reason <> ''),
    ref         text not null default '',                           -- complaint, nonconformance, corrective action
    asked_by    text not null,
    asked_at    timestamptz not null default now(),
    decision    text check (decision in ('approved', 'refused')),
    decided_by  text,
    decided_at  timestamptz,
    refused     text not null default '',
    back        integer check (back between 0 and qty),
    finding     text not null default '',
    done_by     text,
    done_on     date,
    check (decision is null or (decided_by is not null and decided_by <> asked_by)),
    check (done_on is null or (decision = 'approved' and back is not null and done_by is not null))
);
create index sample_moves_ref on sample_moves (sample_id, id);

create table sample_checks (
    id        bigserial primary key,
    sample_id bigint not null references samples (id),
    on_day    date not null,
    place_ok  boolean not null,
    label_ok  boolean not null,
    pack_ok   boolean not null,
    note      text not null default '',
    email     text not null,
    at        timestamptz not null default now()
);
create trigger sample_checks_append_only before update or delete on sample_checks
    for each row execute function wqo_append_only();

create table sample_log (
    id        bigserial primary key,
    sample_id bigint not null references samples (id),
    at        timestamptz not null default now(),
    email     text,
    action    text not null,
    note      text not null default ''
);
create index sample_log_ref on sample_log (sample_id, id);
create trigger sample_log_append_only before update or delete on sample_log
    for each row execute function wqo_append_only();

create function wqo_sample_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'retained samples are kept in the records: ask to dispose of them';
    end if;
    if (new.name, new.item_code, new.lot_no, new.qty, new.retained_on, new.created_by, new.created_at) is distinct from
            (old.name, old.item_code, old.lot_no, old.qty, old.retained_on, old.created_by, old.created_at) then
        raise exception 'sample % keeps its number, item, lot, quantity and day', old.name;
    end if;
    return new;
end $$;
create trigger samples_kept before update or delete on samples for each row execute function wqo_sample_kept();

create function wqo_sample_move_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' or old.decision = 'refused' or old.done_on is not null
            or (new.sample_id, new.kind, new.qty, new.reason, new.ref, new.asked_by, new.asked_at) is distinct from
               (old.sample_id, old.kind, old.qty, old.reason, old.ref, old.asked_by, old.asked_at)
            or (old.decision is not null and (new.decision, new.decided_by, new.decided_at) is distinct from
                (old.decision, old.decided_by, old.decided_at)) then
        raise exception 'a removal of a sample is kept as it was asked for and decided';
    end if;
    return new;
end $$;
create trigger sample_moves_kept before update or delete on sample_moves
    for each row execute function wqo_sample_move_kept();
