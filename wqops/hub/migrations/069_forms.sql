-- ADR-0040 step 40a: forms and approval routes for the whole company (purchase requests, expense claims, leave,
-- contract review ...). A form type is a configuration with versions: drafted, checked, enabled with a signature by
-- someone who did not edit it, then fixed by a fingerprint; a form keeps the version it was started on. A submitted
-- form's route is worked out once (and again when it is sent back to the applicant and submitted anew); each step
-- gives tasks to the people who approve it. Decisions are kept; final states are locked.

create table form_types (
    id           bigserial primary key,
    code         text not null,
    version      integer not null default 1,
    previous_id  bigint references form_types (id),
    config       jsonb not null,
    status       text not null default 'draft' check (status in ('draft', 'enabled', 'retired', 'withdrawn')),
    editors      text[] not null default '{}',
    enabled_by   text,
    enabled_at   timestamptz,
    fingerprint  text,
    created_by   text not null,
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now(),
    unique (code, version),
    check (status not in ('enabled', 'retired') or (enabled_by is not null and fingerprint is not null
           and enabled_by <> created_by and not (enabled_by = any(editors))))
);
create unique index form_types_one_enabled on form_types (code) where status = 'enabled';
create unique index form_types_one_draft on form_types (code) where status = 'draft';
create or replace function wqo_form_type_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'form types are kept: withdraw a draft or retire an enabled one';
    end if;
    if old.status <> 'draft' and (to_jsonb(new) - 'status' - 'updated_at')
            is distinct from (to_jsonb(old) - 'status' - 'updated_at') then
        raise exception 'form type % v% is %: start a new version to change it', old.code, old.version, old.status;
    end if;
    if old.status = 'draft' and new.status = 'enabled' and not exists (
            select 1 from signatures where kind = 'form_type' and ref_id = old.id and email = new.enabled_by) then
        raise exception 'form type % is enabled only with a signature', old.code;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('enabled', 'withdrawn'))
            or (old.status = 'enabled' and new.status = 'retired')) then
        raise exception 'form type % cannot go from % to %', old.code, old.status, new.status;
    end if;
    return new;
end $$;
create trigger form_types_kept before update or delete on form_types
    for each row execute function wqo_form_type_kept();

create table form_docs (
    id            bigserial primary key,
    name          text not null unique,
    type_id       bigint not null references form_types (id),
    applicant     text not null,
    values        jsonb not null default '{}',
    route         jsonb,
    status        text not null default 'draft'
                  check (status in ('draft', 'in_progress', 'returned', 'approved', 'rejected', 'withdrawn')),
    created_at    timestamptz not null default now(),
    submitted_at  timestamptz,
    finished_at   timestamptz,
    updated_at    timestamptz not null default now()
);
create index form_docs_applicant on form_docs (applicant, id);
create or replace function wqo_form_doc_final() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'forms are kept: withdraw it';
    end if;
    if old.status in ('approved', 'rejected', 'withdrawn') then
        raise exception 'form % is %: it is final', old.name, old.status;
    end if;
    if new.type_id <> old.type_id or new.applicant <> old.applicant or new.name <> old.name then
        raise exception 'form % keeps its type, applicant and number', old.name;
    end if;
    return new;
end $$;
create trigger form_docs_final before update or delete on form_docs
    for each row execute function wqo_form_doc_final();

create table form_tasks (
    id            bigserial primary key,
    doc_id        bigint not null references form_docs (id),
    round         integer not null default 1,        -- a new round each time the form is submitted
    step_id       text not null,
    branch        integer not null default 0,
    assignee      text not null,
    on_behalf_of  text,                               -- the approver this delegate stands in for
    kind          text not null default 'approve' check (kind in ('approve', 'cc')),
    state         text not null default 'open'
                  check (state in ('open', 'approved', 'rejected', 'returned', 'skipped', 'transferred', 'read')),
    due_at        timestamptz,
    created_at    timestamptz not null default now(),
    decided_at    timestamptz,
    note          text not null default '',
    signed        boolean not null default false
);
create index form_tasks_mine on form_tasks (assignee, state);
create index form_tasks_doc on form_tasks (doc_id, id);
create or replace function wqo_form_task_once() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'tasks are kept';
    end if;
    if old.state <> 'open' then
        raise exception 'task % is decided: it is kept as it is', old.id;
    end if;
    if (new.doc_id, new.round, new.step_id, new.branch, new.assignee, new.kind, new.created_at)
            is distinct from (old.doc_id, old.round, old.step_id, old.branch, old.assignee, old.kind, old.created_at) then
        raise exception 'task % keeps what it is for and who has it', old.id;
    end if;
    return new;
end $$;
create trigger form_tasks_once before update or delete on form_tasks
    for each row execute function wqo_form_task_once();

-- someone away: their approvals go to a stand-in for a time
create table form_delegations (
    id         bigserial primary key,
    email      text not null,
    delegate   text not null check (delegate <> email),
    starts_on  date not null,
    ends_on    date not null check (ends_on >= starts_on),
    created_by text not null,
    created_at timestamptz not null default now(),
    ended_at   timestamptz
);

create table form_log (
    id      bigserial primary key,
    doc_id  bigint references form_docs (id),
    type_id bigint references form_types (id),
    at      timestamptz not null default now(),
    email   text,
    action  text not null,
    note    text not null default ''
);
create index form_log_doc on form_log (doc_id, id);
create trigger form_log_append_only before update or delete on form_log
    for each row execute function wqo_append_only();
