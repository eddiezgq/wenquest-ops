-- Several nonconformities in one report, each with its rates, disposition and risk; a review board (ADR-0059).
alter table ncr_disposition_types add column deviation boolean not null default false;     -- the product is used after all
alter table ncr_disposition_types add column as_is boolean not null default false;         -- used without being changed
alter table ncr_disposition_types add column instructions boolean not null default false;  -- says how it is worked on
update ncr_disposition_types set deviation = true, as_is = true where code = 'use_as_is';
update ncr_disposition_types set deviation = true, instructions = true where code = 'rework';
insert into ncr_disposition_types (code, name, requires_approval, active, sort, deviation, instructions) values
    ('repair', 'Repair', true, true, 5, true, true) on conflict (code) do nothing;
insert into ncr_disposition_types (code, name, requires_approval, active, sort) values
    ('several', 'Several: see each nonconformity', true, false, 99) on conflict (code) do nothing;

alter table ncr_records add column po_no text not null default '';

create table ncr_settings (
    only_one boolean primary key default true check (only_one),
    board    jsonb not null default '[]',      -- [{email, function}]: who signs a disposition that needs approval
    scale    jsonb,                            -- {max, bands: [{to, text, block, capa}]}; null: no risk scores asked
    set_by   text not null,
    set_at   timestamptz not null default now()
);

create table ncr_lines (
    id           bigserial primary key,
    ncr_id       bigint not null references ncr_records (id),
    no           integer not null check (no >= 1),
    external_no  text not null default '',
    product      text not null default '',
    requirement  text not null default '',
    description  text not null check (description <> ''),
    severity     text not null check (severity in ('critical', 'major', 'minor')),
    source       text not null default '',              -- layer|characteristic|defect of an inspection
    rates        jsonb not null default '[]',           -- [{item_code, layer, failed, n, inspection_id}]
    disposition  text references ncr_disposition_types (code),
    scope        text not null default '',              -- for how long or for what: a purchase order, permanent
    instructions text not null default '',
    pieces       text not null default '',              -- what happens with each nonconforming piece
    lot_reason   text not null default '',              -- why the rest of the lot may go
    risk         text not null default '',
    sev          smallint check (sev between 1 and 10),
    occ          smallint check (occ between 1 and 10),
    det          smallint check (det between 1 and 10),
    rationale    text not null default '',
    withdrawn    text,                                  -- why this one is taken back
    updated_by   text not null,
    updated_at   timestamptz not null default now(),
    unique (ncr_id, no)
);

create table ncr_board_signs (
    id       bigserial primary key,
    ncr_id   bigint not null references ncr_records (id),
    email    text not null,
    function text not null default '',
    note     text not null default '',
    at       timestamptz not null default now()
);
create trigger ncr_board_signs_append_only before update or delete on ncr_board_signs
    for each row execute function wqo_append_only();

create or replace function wqo_ncr_line_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'nonconformities are kept: withdraw one with a reason';
    end if;
    if (select status from ncr_records where id = new.ncr_id for share) not in ('open', 'contained') then
        raise exception 'the disposition is submitted: its nonconformities cannot change';
    end if;
    if tg_op = 'UPDATE' and (new.ncr_id, new.no) is distinct from (old.ncr_id, old.no) then
        raise exception 'a nonconformity stays in its report';
    end if;
    return new;
end $$;
create trigger ncr_lines_kept before insert or update or delete on ncr_lines
    for each row execute function wqo_ncr_line_kept();
