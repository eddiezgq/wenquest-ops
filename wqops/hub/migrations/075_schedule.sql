-- The scheduling board (ADR-0036): jobs with their operations in order, each on a work centre for so many minutes,
-- placed in time by people (or by a suggestion a person applies). Every move is logged; nothing is deleted.
create table sched_jobs (
    id          bigserial primary key,
    name        text not null unique,
    item_code   text not null default '',
    part        text not null check (part <> ''),
    qty         integer not null check (qty >= 1),
    due         date,
    estimate_id bigint references quote_estimates (id),
    status      text not null default 'open' check (status in ('open', 'done', 'void')),
    created_by  text not null,
    created_at  timestamptz not null default now()
);
create unique index sched_jobs_one_per_estimate on sched_jobs (estimate_id) where estimate_id is not null;

create table sched_ops (
    id          bigserial primary key,
    job_id      bigint not null references sched_jobs (id),
    seq         integer not null check (seq >= 1),
    operation   text not null check (operation <> ''),
    work_center text not null check (work_center <> ''),
    minutes     numeric not null check (minutes > 0),
    start_at    timestamptz,
    unique (job_id, seq)
);

create table sched_log (
    id      bigserial primary key,
    job_id  bigint references sched_jobs (id),
    op_id   bigint references sched_ops (id),
    email   text not null,
    action  text not null,
    note    text not null default '',
    at      timestamptz not null default now()
);
create trigger sched_log_append_only before update or delete on sched_log
    for each row execute function wqo_append_only();
create trigger sched_jobs_kept before delete on sched_jobs for each row execute function wqo_append_only();
create trigger sched_ops_kept before delete on sched_ops for each row execute function wqo_append_only();
