-- ADR-0042 §2 (ADR-0036's shop-floor reporting folded in): work reports. Each time an operator finishes some work on
-- a lot at an operation, one row: how many good, how many scrap, how long, on which machine and shift. Scanned or
-- typed (marked). Append-only; a wrong report is voided with the reason. The scheduling board (ADR-0036) reads these.

create table work_reports (
    id          bigserial primary key,
    item_code   text not null check (item_code <> ''),
    lot_no      text not null check (lot_no <> ''),
    operation   text not null check (operation <> ''),
    work_order  text not null default '',
    qty_good    numeric not null check (qty_good >= 0),
    qty_scrap   numeric not null default 0 check (qty_scrap >= 0),
    minutes     numeric check (minutes > 0),                -- null: time not reported (unknown, not zero)
    machine     text not null default '',
    shift       text not null default '',
    scanned     boolean not null,
    note        text not null default '',
    voids       bigint references work_reports (id),
    email       text not null,
    at          timestamptz not null default now(),
    check (qty_good + qty_scrap > 0 or voids is not null)
);
create index work_reports_lot on work_reports (item_code, lower(lot_no));
create unique index work_reports_one_void on work_reports (voids) where voids is not null;
create trigger work_reports_append_only before update or delete on work_reports
    for each row execute function wqo_append_only();
