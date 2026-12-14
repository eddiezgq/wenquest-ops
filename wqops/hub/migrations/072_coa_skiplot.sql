-- Incoming inspection, step 42f (ADR-0042 §6).
--
-- Certificates of analysis (COA): the supplier's report on a lot, kept as a file on the hub. Its values are read by
-- the AI or typed by a person, then checked by a person; only a checked COA is compared with the plan's limits.
-- Checking freezes it; a wrong one is voided with a reason, never edited after.
create table iqc_coas (
    id             bigserial primary key,
    inspection_id  bigint not null references iqc_inspections (id),
    file_sha       text not null,
    file_name      text not null,
    text_status    text not null default '',
    status         text not null default 'new' check (status in ('new', 'read', 'checked', 'void')),
    read_by_ai_run bigint,
    created_by     text not null,
    created_at     timestamptz not null default now(),
    checked_by     text,
    checked_at     timestamptz,
    void_reason    text,
    check (status <> 'checked' or (checked_by is not null and checked_at is not null)),
    check (status <> 'void' or void_reason is not null)
);

create table iqc_coa_values (
    id             bigserial primary key,
    coa_id         bigint not null references iqc_coas (id),
    printed_name   text not null,                 -- as the certificate says it
    characteristic text,                          -- the plan's characteristic it is; null: not in the plan
    value          numeric,
    passed         boolean,
    unit           text not null default '',
    source         text not null check (source in ('ai', 'person')),
    sort           integer not null default 0
);

create or replace function wqo_coa_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'certificates are kept: void it with a reason';
    end if;
    if old.status in ('checked', 'void') and (new.status <> 'void' or old.status = 'void') then
        raise exception 'certificate % is %: it is kept as it is', old.id, old.status;
    end if;
    if (new.inspection_id, new.file_sha, new.created_by, new.created_at)
            is distinct from (old.inspection_id, old.file_sha, old.created_by, old.created_at) then
        raise exception 'certificate % keeps its file and inspection', old.id;
    end if;
    return new;
end $$;
create trigger iqc_coas_kept before update or delete on iqc_coas
    for each row execute function wqo_coa_kept();

create or replace function wqo_coa_values_kept() returns trigger language plpgsql as $$
declare st text;
begin
    select status into st from iqc_coas where id = coalesce(old.coa_id, new.coa_id);
    if st in ('checked', 'void') then
        raise exception 'the certificate is %: its values are kept as they are', st;
    end if;
    return coalesce(new, old);
end $$;
create trigger iqc_coa_values_kept before insert or update or delete on iqc_coa_values
    for each row execute function wqo_coa_values_kept();

-- Skip-lot (general characteristics tested on one lot in every N once earned). The rule is the company's; each change
-- is a new row. A switch per supplier's item is confirmed by a person with a reason, like the inspection levels.
create table iqc_skip_rules (
    id         bigserial primary key,
    qualify    integer check (qualify is null or qualify >= 2),
    every      integer check (every is null or every between 2 and 20),
    email      text not null,
    at         timestamptz not null default now(),
    check ((qualify is null) = (every is null))
);

create table iqc_skip_switches (
    id         bigserial primary key,
    supplier   text not null,
    item_code  text not null,
    every      integer not null check (every between 1 and 20),
    reason     text not null check (reason <> ''),
    email      text not null,
    at         timestamptz not null default now()
);

alter table iqc_inspections add column skipped text[] not null default '{}';

create trigger iqc_skip_rules_append_only before update or delete on iqc_skip_rules
    for each row execute function wqo_append_only();
create trigger iqc_skip_switches_append_only before update or delete on iqc_skip_switches
    for each row execute function wqo_append_only();

-- which characteristics a lot skipped is part of what was sampled: it never changes
create or replace function wqo_iqc_inspection_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'inspections are kept: void it with a reason';
    end if;
    if (new.name, new.plan_id, new.item_code, new.receipt, new.supplier, new.lot_qty, new.level, new.sampling_row_id,
            new.n, new.ac, new.re, new.unverified, new.created_by, new.created_at, new.skipped)
            is distinct from (old.name, old.plan_id, old.item_code, old.receipt, old.supplier, old.lot_qty, old.level,
            old.sampling_row_id, old.n, old.ac, old.re, old.unverified, old.created_by, old.created_at, old.skipped) then
        raise exception 'inspection % cannot change what was sampled', old.id;
    end if;
    if old.status <> 'in_progress' and ((new.result, new.defectives, new.signed_by, new.signed_at, new.lot_no)
            is distinct from (old.result, old.defectives, old.signed_by, old.signed_at, old.lot_no)) then
        raise exception 'inspection % is signed: its result cannot change', old.id;
    end if;
    if old.status in ('released', 'rejected', 'void') and ((new.decided_by, new.decided_at, new.decision_note,
            new.void_reason) is distinct from (old.decided_by, old.decided_at, old.decision_note, old.void_reason)) then
        raise exception 'inspection % is %: the decision cannot change', old.id, old.status;
    end if;
    if (old.ncr_id is not null and new.ncr_id is distinct from old.ncr_id)
            or (old.draft_id is not null and new.draft_id is distinct from old.draft_id) then
        raise exception 'inspection % keeps its nonconformance report and its draft', old.id;
    end if;
    -- a signed inspection is decided, never voided: a rejected lot is not sampled again
    if not (old.status = new.status or (old.status = 'in_progress' and new.status in ('judged', 'void'))
            or (old.status = 'judged' and new.status in ('released', 'rejected'))) then
        raise exception 'inspection % cannot go from % to %', old.id, old.status, new.status;
    end if;
    return new;
end $$;

alter table iqc_log drop constraint iqc_log_kind_check;
alter table iqc_log add constraint iqc_log_kind_check
    check (kind in ('row', 'plan', 'inspection', 'rule', 'setting', 'skip_rule', 'skip', 'coa'));

-- the AI reading a certificate is recorded like every AI run
alter table ai_runs drop constraint ai_runs_kind_check;
alter table ai_runs add constraint ai_runs_kind_check
    check (kind in ('ask', 'brief', 'draft', 'classify', 'ledger', 'workflow', 'document', 'setup', 'cause', 'fmea',
                    'plm-impact', 'plm-names', 'plm-manual', 'form_draft', 'form_summary', 'coa'));
