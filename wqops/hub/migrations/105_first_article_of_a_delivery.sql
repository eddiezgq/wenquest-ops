-- The first article of a delivery of bought goods (ADR-0070): over the incoming inspections of one purchase order.

create table first_lots (
    id         bigserial primary key,
    name       text not null unique,
    supplier   text not null,
    po_no      text not null default '',
    reasons    jsonb not null,
    note       text not null default '',                  -- what the other reason is
    refs       jsonb not null default '{}',               -- {change, ncr, capa, scar}
    risk_in    jsonb not null default '[]',
    risk_note  text not null default '',
    status     text not null default 'open' check (status in ('open', 'decided', 'void')),
    verdict    text check (verdict in ('approved', 'conditional', 'rejected')),
    comments   text not null default '',
    decided_by text,
    decided_at timestamptz,
    void_reason text,
    created_by text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (status <> 'decided' or (verdict is not null and decided_by is not null and decided_at is not null)),
    check (verdict is null or verdict = 'approved' or comments <> ''),
    check (status <> 'void' or void_reason is not null)
);
alter table iqc_inspections add column first_lot_id bigint references first_lots (id);
create index iqc_inspections_first_lot on iqc_inspections (first_lot_id) where first_lot_id is not null;

create table first_lot_settings (
    only_one       boolean primary key default true check (only_one),
    restart_months integer check (restart_months between 1 and 120),
    set_by         text not null,
    set_at         timestamptz not null default now()
);
create table first_lot_log (
    id           bigserial primary key,
    first_lot_id bigint not null references first_lots (id),
    at           timestamptz not null default now(),
    email        text,
    action       text not null,
    note         text not null default ''
);
create index first_lot_log_ref on first_lot_log (first_lot_id, id);
create trigger first_lot_log_append_only before update or delete on first_lot_log
    for each row execute function wqo_append_only();

create function wqo_first_lot_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' or old.status in ('decided', 'void') then
        raise exception 'first article % is %: it cannot change', old.name, old.status;
    end if;
    return new;
end $$;
create trigger first_lots_kept before update or delete on first_lots
    for each row execute function wqo_first_lot_kept();

-- an inspection leaves a first article only while nothing is decided about it
create function wqo_first_lot_inspection_kept() returns trigger language plpgsql as $$
begin
    if new.first_lot_id is distinct from old.first_lot_id and exists (select 1 from first_lots where id in
            (old.first_lot_id, new.first_lot_id) and status = 'decided') then
        raise exception 'the first article of this inspection is decided';
    end if;
    return new;
end $$;
create trigger iqc_inspections_first_lot_kept before update of first_lot_id on iqc_inspections
    for each row execute function wqo_first_lot_inspection_kept();
