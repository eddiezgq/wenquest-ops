-- Documents already in force when a company starts (ADR-0046): approved before, on paper or in another system. Someone
-- in Quality who neither uploaded nor confirmed them compares the list with the company's master list and signs once.
create table doc_adoptions (
    id         bigserial primary key,
    signed_by  text not null,
    signed_at  timestamptz not null default now(),
    basis      text not null check (basis <> ''),       -- where the original approvals are and what the list was compared with
    accepted   text not null default '',                -- why documents with a remark were taken as they are
    documents  integer not null check (documents > 0)
);
create trigger doc_adoptions_append_only before update or delete on doc_adoptions
    for each row execute function wqo_append_only();
alter table documents add column adoption bigint references doc_adoptions (id);

-- taking documents in this way ends when the library is complete; opening it again needs a reason
create table doc_adoption_door (
    id      bigserial primary key,
    at      timestamptz not null default now(),
    email   text not null,
    is_open boolean not null,
    reason  text not null check (reason <> '')
);
create trigger doc_adoption_door_append_only before update or delete on doc_adoption_door
    for each row execute function wqo_append_only();

-- further types a company keeps under approval and revision (specifications, for example)
alter table doc_type_settings add column controlled boolean not null default false;
