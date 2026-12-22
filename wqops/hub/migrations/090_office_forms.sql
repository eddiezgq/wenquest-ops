-- The office forms in one step (ADR-0051): who approves where nobody else is set, and who someone reports to.
create table form_settings (
    only_one   boolean primary key default true check (only_one),
    approvers  text[] not null default '{}',      -- the first one; the second for the first one's own forms
    set_by     text not null,
    set_at     timestamptz not null default now()
);
alter table users add column reports_to text;     -- set in the workspace; the company file goes first
