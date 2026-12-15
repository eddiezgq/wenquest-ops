-- Which operation and tool make each characteristic, from 问渠 CAM (ADR-0043 43b). Every table is kept; the latest
-- for an item is the one used.
create table cam_operation_tables (
    id           bigserial primary key,
    item_code    text not null,
    drawing_no   text not null default '',
    drawing_rev  text not null default '',
    doc          jsonb not null,               -- wqo-cam-operations/1, checked and trimmed
    fingerprint  text not null,
    source       text not null default '',
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create index cam_operation_tables_item on cam_operation_tables (item_code, id desc);
create trigger cam_operation_tables_append_only before update or delete on cam_operation_tables
    for each row execute function wqo_append_only();
