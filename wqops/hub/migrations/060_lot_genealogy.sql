-- ADR-0042 step 42b: lot genealogy. Every shop-floor move of material is one row, scanned (or typed, and then marked
-- so): issue (an incoming lot into a production lot), split, merge, rework (out to a rework route and back), substitute
-- (an approved substitute item used instead), scrap. With the incoming lots used by production records (17i) they
-- make a graph; forward and backward tracing and the smallest recall set are computed from it.

create table lot_moves (
    id          bigserial primary key,
    kind        text not null check (kind in ('issue', 'split', 'merge', 'rework', 'substitute', 'scrap')),
    from_item   text not null,
    from_lot    text not null check (from_lot <> ''),
    to_item     text,                                   -- null for scrap
    to_lot      text,
    qty         numeric not null check (qty > 0),
    scanned     boolean not null,                       -- false: typed in; tracing through it is not certain
    route       text not null default '',               -- rework: the rework route / where it went
    substitute_id bigint,                               -- substitute: the approved substitution used
    note        text not null default '',
    at          timestamptz not null default now(),
    email       text not null,
    check ((kind = 'scrap') = (to_lot is null)),
    check (kind = 'scrap' or (to_item is not null and to_lot <> ''))
);
create index lot_moves_from on lot_moves (from_item, lower(from_lot));
create index lot_moves_to on lot_moves (to_item, lower(to_lot));
create trigger lot_moves_append_only before update or delete on lot_moves
    for each row execute function wqo_append_only();

-- approved substitutes: only these may be used instead of the item (ADR-0042 §2)
create table lot_substitutes (
    id            bigserial primary key,
    item_code     text not null,
    substitute    text not null,
    for_item      text,                                 -- only in this product, or any when null
    valid_until   date,
    reason        text not null check (reason <> ''),
    approved_by   text not null,
    approved_at   timestamptz not null default now(),
    withdrawn_at  timestamptz,
    check (item_code <> substitute)
);
alter table lot_moves add constraint lot_moves_substitute foreign key (substitute_id) references lot_substitutes (id);
