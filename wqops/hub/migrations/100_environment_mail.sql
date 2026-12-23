-- The monitoring system's weekly mail (ADR-0062): what came, from whom, and what was read from it. The mail itself is
-- not kept; when it held no export, its first words are, so that a person can see what it was.
create table env_mails (
    id      bigserial primary key,
    at      timestamptz not null default now(),
    sender  text not null default '',
    subject text not null default '',
    files   integer not null default 0,              -- exports read from it
    new     integer not null default 0,              -- readings that were new
    note    text not null default ''                 -- why nothing was read, and the first words of the mail
);
create trigger env_mails_append_only before update or delete on env_mails
    for each row execute function wqo_append_only();
