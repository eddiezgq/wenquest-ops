-- ADR-0042 step 42d (part 1): control plans. A control plan says, operation by operation, which product and process
-- characteristics are checked, to what specification, how, how many pieces how often, how it is recorded and what to
-- do when a check fails. Its skeleton comes from the process flow chart, the PFMEA and the inspection spec; a person
-- completes it. It is a controlled document: approved with a signature by someone who did not own or edit it, then
-- fixed with a fingerprint; revised as a new version. Process checks are recorded against its rows, and what is due
-- is worked out from the work reports by code.

create table control_plans (
    id              bigserial primary key,
    name            text not null,
    version         integer not null default 1 check (version >= 1),
    previous_id     bigint references control_plans (id),
    title           text not null check (title <> ''),
    item_code       text not null check (item_code <> ''),
    phase           text not null default 'production' check (phase in ('prototype', 'pre_launch', 'production')),
    flow_chart      text,                       -- the flow chart (name) the skeleton came from
    fmea            text,                       -- the PFMEA (name)
    spec_id         bigint references inspection_specs (id),
    owner           text,
    status          text not null default 'draft' check (status in ('draft', 'approved', 'superseded', 'withdrawn')),
    editors         text[] not null default '{}',
    approved_by     text,
    approved_at     timestamptz,
    fingerprint     text,
    withdraw_reason text,
    created_by      text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    unique (name, version),
    check (status not in ('approved', 'superseded') or (approved_by is not null and approved_at is not null
           and fingerprint is not null and approved_by is distinct from owner
           and approved_by <> created_by and not (approved_by = any(editors)))),
    check (status in ('approved', 'superseded') or (approved_by is null and approved_at is null
           and fingerprint is null)),
    check (status <> 'withdrawn' or withdraw_reason is not null)
);
create unique index control_plans_one_draft on control_plans (name) where status = 'draft';
create unique index control_plans_one_approved on control_plans (item_code, phase) where status = 'approved';

create or replace function wqo_control_plan_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'control plans are kept: withdraw a draft with a reason';
    end if;
    if (new.name, new.version, new.previous_id, new.created_by, new.created_at)
            is distinct from (old.name, old.version, old.previous_id, old.created_by, old.created_at) then
        raise exception 'control plan % keeps its number, version and origin', old.name;
    end if;
    if not (old.editors <@ new.editors) then
        raise exception 'control plan % keeps everyone who edited it', old.name;
    end if;
    if old.status <> 'draft' and (to_jsonb(new) - 'status' - 'updated_at') is distinct from
            (to_jsonb(old) - 'status' - 'updated_at') then
        raise exception 'control plan % v% is %: it is fixed (revise it as a new version)', old.name, old.version,
            old.status;
    end if;
    if old.status = 'draft' and new.status = 'approved' and not exists (
            select 1 from signatures where kind = 'control_plan' and ref_id = old.id and email = new.approved_by) then
        raise exception 'control plan % is approved only with the approver''s signature', old.name;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('approved', 'withdrawn'))
            or (old.status = 'approved' and new.status = 'superseded')) then
        raise exception 'control plan % cannot go from % to %', old.name, old.status, new.status;
    end if;
    return new;
end $$;
create trigger control_plans_kept before update or delete on control_plans
    for each row execute function wqo_control_plan_kept();

create table control_plan_rows (
    id             bigserial primary key,
    plan_id        bigint not null references control_plans (id),
    seq            integer not null,
    op_code        text not null default '',       -- the operation number, e.g. 20
    op_name        text not null default '',
    machine        text not null default '',
    char_no        text not null default '',       -- the characteristic number (balloon) in the spec, if one
    char_kind      text not null default 'product' check (char_kind in ('product', 'process')),
    characteristic text not null default '',
    special        text not null default '' check (special in ('', 'CC', 'SC')),
    spec           text not null default '',       -- the specification or tolerance, as written
    method         text not null default '',       -- evaluation and measurement technique
    gauge          text not null default '',
    sample_size    integer check (sample_size >= 1),
    freq_kind      text check (freq_kind in ('pieces', 'hours', 'shift', 'lot', 'setup', 'all')),
    freq_n         numeric check (freq_n > 0),     -- every N pieces or N hours
    record         text not null default '',       -- how the result is recorded
    reaction       text not null default '',       -- the reaction plan
    fmea_seqs      integer[] not null default '{}',-- PFMEA rows it controls
    origin         text not null default 'person' check (origin in ('person', 'flow', 'fmea', 'spec')),
    unique (plan_id, seq),
    check ((freq_kind in ('pieces', 'hours')) = (freq_n is not null))
);

create or replace function wqo_control_plan_row_kept() returns trigger language plpgsql as $$
declare
    st text;
begin
    select status into st from control_plans where id = (case when tg_op = 'DELETE' then old.plan_id
                                                              else new.plan_id end) for share;
    if st <> 'draft' then
        raise exception 'the control plan is %: its rows are fixed', st;
    end if;
    if tg_op = 'UPDATE' and new.plan_id <> old.plan_id then
        raise exception 'a row stays in its control plan';
    end if;
    return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger control_plan_rows_kept before insert or update or delete on control_plan_rows
    for each row execute function wqo_control_plan_row_kept();

create table control_plan_log (
    id       bigserial primary key,
    plan_id  bigint not null references control_plans (id),
    at       timestamptz not null default now(),
    email    text,
    action   text not null,
    note     text not null default ''
);
create index control_plan_log_ref on control_plan_log (plan_id, id);
create trigger control_plan_log_append_only before update or delete on control_plan_log
    for each row execute function wqo_append_only();

-- process checks made under an approved control plan row
create table cp_checks (
    id        bigserial primary key,
    plan_id   bigint not null references control_plans (id),
    row_seq   integer not null,
    lot_no    text not null check (lot_no <> ''),
    samples   integer not null check (samples >= 1),
    result    text not null check (result in ('ok', 'not_ok')),
    readings  text not null default '',
    note      text not null default '',
    ncr_id    bigint references ncr_records (id),
    email     text not null,
    at        timestamptz not null default now()
);
create index cp_checks_lot on cp_checks (plan_id, lower(lot_no));
create trigger cp_checks_append_only before update or delete on cp_checks
    for each row execute function wqo_append_only();
