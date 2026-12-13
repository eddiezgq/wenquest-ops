-- ADR-0042 step 42c: containment as records, not a sentence. Each place where suspect parts of a nonconformance are
-- held is one row with the quantity held; what happens to them is appended: sorted good, scrapped, returned, sent to
-- rework, and the result of inspecting the rework again. Physical counts of what is still held and still in rework
-- close the books: held = good + rework sent + scrapped + returned + still held, and rework sent = rework good +
-- rework scrapped + still in rework. A report whose holds do not balance cannot be closed.
-- The floor reports quickly (scan, quantity, photo); description and cause are written later by Quality.

create table ncr_holds (
    id          bigserial primary key,
    ncr_id      bigint not null references ncr_records (id),
    location    text not null check (location <> ''),
    lot_no      text not null default '',
    qty_held    numeric not null check (qty_held > 0),
    email       text not null,
    at          timestamptz not null default now()
);
create index ncr_holds_ncr on ncr_holds (ncr_id);
create trigger ncr_holds_append_only before update or delete on ncr_holds
    for each row execute function wqo_append_only();

create table ncr_hold_entries (
    id          bigserial primary key,
    hold_id     bigint not null references ncr_holds (id),
    kind        text not null check (kind in ('good', 'scrap', 'return', 'rework', 'rework_good', 'rework_scrap',
                                                'count_held', 'count_rework', 'void')),
    qty         numeric check (qty >= 0),               -- null only for void
    route       text not null default '',               -- rework: the rework route
    voids       bigint references ncr_hold_entries (id),
    note        text not null default '',
    email       text not null,
    at          timestamptz not null default now(),
    check ((kind = 'void') = (voids is not null)),
    check ((kind = 'void') = (qty is null)),
    check (kind <> 'void' or note <> '')                -- a void says why
);
create index ncr_hold_entries_hold on ncr_hold_entries (hold_id);
create trigger ncr_hold_entries_append_only before update or delete on ncr_hold_entries
    for each row execute function wqo_append_only();

create table ncr_photos (
    id           bigserial primary key,
    ncr_id       bigint not null references ncr_records (id),
    sha256       text not null check (length(sha256) = 64),
    content_type text not null,
    email        text not null,
    at           timestamptz not null default now()
);
create index ncr_photos_ncr on ncr_photos (ncr_id);
create trigger ncr_photos_append_only before update or delete on ncr_photos
    for each row execute function wqo_append_only();

alter table ncr_records add column reported_on_floor boolean not null default false;
