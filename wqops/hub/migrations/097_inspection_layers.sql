-- Incoming inspection in layers, defects by severity (ADR-0058). Plans and inspections without layers are as before.
alter table iqc_plans add column layers jsonb;      -- [{name, how: table|fixed|ask, n, aql}]; null: one sample
alter table iqc_plans add column accept jsonb;      -- {critical, major, minor}: a number, or 'table' for the row's Ac

create or replace function wqo_iqc_plan_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'inspection plans are kept: discard a draft or retire a plan';
    end if;
    if old.status <> 'draft' and (new.item_code, new.version, new.aql, new.characteristics::text, new.layers::text,
            new.accept::text, new.fingerprint, new.enabled_by, new.enabled_at, new.created_by) is distinct from
            (old.item_code, old.version, old.aql, old.characteristics::text, old.layers::text, old.accept::text,
            old.fingerprint, old.enabled_by, old.enabled_at, old.created_by) then
        raise exception 'plan % is % and cannot change: make a new version', old.id, old.status;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('enabled', 'discarded'))
            or (old.status = 'enabled' and new.status = 'retired')) then
        raise exception 'plan % cannot go from % to %', old.id, old.status, new.status;
    end if;
    return new;
end $$;

alter table iqc_inspections alter column sampling_row_id drop not null;
alter table iqc_inspections add column layered boolean not null default false;
alter table iqc_inspections add constraint iqc_inspections_row check (layered or sampling_row_id is not null);
alter table iqc_inspections add column po_no text not null default '';
alter table iqc_inspections add column mfg_date date;
alter table iqc_inspections add column exp_date date;

create or replace function wqo_iqc_inspection_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'inspections are kept: void it with a reason';
    end if;
    if (new.name, new.plan_id, new.item_code, new.receipt, new.supplier, new.lot_qty, new.level, new.sampling_row_id,
            new.unverified, new.created_by, new.created_at, new.skipped, new.layered)
            is distinct from (old.name, old.plan_id, old.item_code, old.receipt, old.supplier, old.lot_qty, old.level,
            old.sampling_row_id, old.unverified, old.created_by, old.created_at, old.skipped, old.layered)
            -- in layers, the largest sample is known when the inspector signs
            or ((new.n, new.ac, new.re) is distinct from (old.n, old.ac, old.re)
                and not (old.layered and old.status = 'in_progress')) then
        raise exception 'inspection % cannot change what was sampled', old.id;
    end if;
    if old.status <> 'in_progress' and ((new.result, new.defectives, new.signed_by, new.signed_at, new.lot_no,
            new.po_no, new.mfg_date, new.exp_date) is distinct from (old.result, old.defectives, old.signed_by,
            old.signed_at, old.lot_no, old.po_no, old.mfg_date, old.exp_date)) then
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

create table iqc_layers (
    inspection_id   bigint not null references iqc_inspections (id),
    no              integer not null check (no >= 1),
    name            text not null,
    how             text not null check (how in ('table', 'fixed', 'ask')),
    sampling_row_id bigint references iqc_sampling_rows (id),
    planned_n       integer check (planned_n >= 1),        -- what the table or the plan says; null: the inspector says
    table_ac        integer check (table_ac >= 0),
    n               integer check (n >= 1),                -- what was sampled
    reason          text not null default '',              -- why it is another number than planned
    checked_by      text,                                  -- all n were checked, says this person
    checked_at      timestamptz,
    result          jsonb,                                 -- by severity: units failing and the number allowed
    primary key (inspection_id, no),
    check ((how = 'table') = (sampling_row_id is not null)),
    check (checked_by is null or n is not null)
);

create table iqc_defects (
    id             bigserial primary key,
    inspection_id  bigint not null references iqc_inspections (id),
    layer_no       integer not null,
    sample         integer not null check (sample >= 1),
    characteristic text not null,
    defect         text not null default '',               -- from the plan's list, or in the inspector's words
    severity       text not null check (severity in ('critical', 'major', 'minor')),
    note           text not null default '',
    entered_by     text not null,
    entered_at     timestamptz not null default now(),
    struck_by      text,                                   -- entered by mistake: struck out, not deleted
    struck_at      timestamptz,
    foreign key (inspection_id, layer_no) references iqc_layers (inspection_id, no)
);
create unique index iqc_defects_once on iqc_defects (inspection_id, layer_no, sample, characteristic, defect)
    where struck_by is null;

create or replace function wqo_iqc_layer_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'inspection records are kept';
    end if;
    if (select status from iqc_inspections where id = new.inspection_id for share) <> 'in_progress' then
        raise exception 'the inspection is signed: its layers and defects cannot change';
    end if;
    if tg_op = 'UPDATE' and tg_table_name = 'iqc_defects' then
        if old.struck_by is not null or (new.inspection_id, new.layer_no, new.sample, new.characteristic, new.defect,
                new.severity, new.note, new.entered_by, new.entered_at) is distinct from (old.inspection_id,
                old.layer_no, old.sample, old.characteristic, old.defect, old.severity, old.note, old.entered_by,
                old.entered_at) then
            raise exception 'a defect is struck out, not changed';
        end if;
    end if;
    return new;
end $$;
create trigger iqc_layers_kept before insert or update or delete on iqc_layers
    for each row execute function wqo_iqc_layer_kept();
create trigger iqc_defects_kept before insert or update or delete on iqc_defects
    for each row execute function wqo_iqc_layer_kept();

-- a sampling table row used by a layer keeps its numbers too
create or replace function wqo_iqc_row_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'sampling table rows are kept: archive it';
    end if;
    if (exists (select 1 from iqc_inspections where sampling_row_id = old.id)
            or exists (select 1 from iqc_layers where sampling_row_id = old.id)) and (
            (new.aql, new.level, new.lot_min, new.lot_max, new.n, new.ac, new.re, new.source) is distinct from
            (old.aql, old.level, old.lot_min, old.lot_max, old.n, old.ac, old.re, old.source)
            or (old.verified_by is not null and new.verified_by is null)) then
        raise exception 'sampling table row % is used by an inspection: archive it and add a new one', old.id;
    end if;
    return new;
end $$;
