-- ADR-0042 step 42a: inspection follows the drawing revision.
-- When a change (17g / 26d) is implemented, every part it changes that has an inspection specification or an incoming
-- inspection plan is put on hold: new inspections of that part are refused until a new version made after the change
-- is released (the specification) or enabled (the incoming plan). Lots record the revisions they were made and
-- inspected to. Concessions and trial lots are registered on their own, with a quantity, an end date and who agreed.

create table inspection_holds (
    id              bigserial primary key,
    part_code       text not null,
    change_id       bigint not null references changes (id),
    change_name     text not null,
    spec_id         bigint references inspection_specs (id),    -- the released specification held, if any
    plan_id         bigint references iqc_plans (id),           -- the enabled incoming plan held, if any
    spec_open       boolean not null,
    plan_open       boolean not null,
    created_at      timestamptz not null default now(),
    spec_cleared_by bigint references inspection_specs (id),
    plan_cleared_by bigint references iqc_plans (id),
    cleared_at      timestamptz,
    unique (part_code, change_id),
    check (spec_open or spec_id is null or spec_cleared_by is not null),
    check (plan_open or plan_id is null or plan_cleared_by is not null)
);
create index inspection_holds_open on inspection_holds (part_code) where spec_open or plan_open;

-- the revisions a lot was made / inspected to (ADR-0042 §1 "生效点记到批次")
alter table prod_records add column drawing_rev text;
alter table prod_records add column spec_id bigint references inspection_specs (id);
alter table iqc_inspections add column drawing_rev text;
alter table iqc_inspections add column spec_id bigint references inspection_specs (id);

create table concessions (
    id              bigserial primary key,
    name            text not null unique,                        -- CON-00001
    kind            text not null check (kind in ('concession', 'trial')),
    part_code       text not null,
    qty_limit       numeric not null check (qty_limit > 0),
    qty_used        numeric not null default 0 check (qty_used >= 0),
    valid_until     date not null,
    lots            text not null default '',                    -- which lots it may cover
    reason          text not null check (reason <> ''),
    status          text not null default 'active' check (status in ('active', 'expired', 'used_up', 'cancelled')),
    approved_by     text not null,
    approved_at     timestamptz not null default now(),
    created_by      text not null,
    cancel_reason   text,
    check (status <> 'cancelled' or coalesce(cancel_reason, '') <> '')
);
create index concessions_part on concessions (part_code, id desc);

create table concession_uses (
    id              bigserial primary key,
    concession_id   bigint not null references concessions (id),
    lot_no          text not null check (lot_no <> ''),
    qty             numeric not null check (qty > 0),
    at              timestamptz not null default now(),
    email           text not null
);
create trigger concession_uses_append_only before update or delete on concession_uses
    for each row execute function wqo_append_only();

create or replace function wqo_concession_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'concessions are kept: cancel one with a reason';
    end if;
    if (new.name, new.kind, new.part_code, new.qty_limit, new.valid_until, new.lots, new.reason, new.approved_by,
            new.approved_at, new.created_by) is distinct from (old.name, old.kind, old.part_code, old.qty_limit,
            old.valid_until, old.lots, old.reason, old.approved_by, old.approved_at, old.created_by) then
        raise exception 'concession % is signed and cannot change: cancel it and register a new one', old.name;
    end if;
    if old.status <> 'active' and new.status is distinct from old.status then
        raise exception 'concession % is % already', old.name, old.status;
    end if;
    if new.qty_used < old.qty_used then
        raise exception 'concession %: the quantity used only grows', old.name;
    end if;
    return new;
end $$;
create trigger concessions_kept before update or delete on concessions
    for each row execute function wqo_concession_kept();
