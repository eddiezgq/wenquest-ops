-- Notices (ADR-0040 40b): in the workspace and, when the owner turns it on, by email through the company's own mail
-- server. A notice holds only a title, a number and a link, never the content of a form. Each email sent or failed is
-- recorded. Reminders for overdue approvals are sent once each: to the approver when due, to their manager when twice
-- as late (escalation is a notice, it does not move the task).
create table notices (
    id          bigserial primary key,
    email       text not null,
    kind        text not null,              -- task, returned, approved, rejected, cc, reminder, escalated
    title       text not null,
    ref_name    text not null default '',
    link        text not null default '',
    created_at  timestamptz not null default now(),
    read_at     timestamptz
);
create index notices_mine on notices (email, read_at);

create table notice_mail (
    id          bigserial primary key,
    notice_id   bigint not null references notices (id),
    email       text not null,
    status      text not null default 'queued' check (status in ('queued', 'sent', 'failed', 'off')),
    attempts    integer not null default 0,
    error       text not null default '',
    sent_at     timestamptz,
    created_at  timestamptz not null default now()
);
create index notice_mail_queued on notice_mail (status) where status = 'queued';

-- one row: whether email goes out at all (default off), changed only by the owner and recorded
create table notice_settings (
    id          integer primary key default 1 check (id = 1),
    email_on    boolean not null default false,
    changed_by  text,
    changed_at  timestamptz
);
insert into notice_settings (id) values (1);

create table notice_settings_log (
    id          bigserial primary key,
    at          timestamptz not null default now(),
    email       text not null,
    email_on    boolean not null
);

-- a person may turn their own emails off
create table notice_optout (
    email       text primary key,
    at          timestamptz not null default now()
);

-- reminders already sent for a task, so each goes once
create table form_reminders (
    task_id     bigint not null references form_tasks (id),
    kind        text not null check (kind in ('reminder', 'escalated')),
    sent_at     timestamptz not null default now(),
    primary key (task_id, kind)
);

create function notice_settings_log_only_grows() returns trigger language plpgsql as $$
begin
    raise exception 'the notice settings log is only added to';
end $$;
create trigger notice_settings_log_kept before update or delete on notice_settings_log
    for each row execute function notice_settings_log_only_grows();
