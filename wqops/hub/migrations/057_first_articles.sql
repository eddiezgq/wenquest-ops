-- ADR-0038 step 38b: first article inspection reports, after the three forms of AS9102 (no certification claimed).
-- Form 1 (part), form 2 (materials, special processes, functional tests) and form 3 (one result per characteristic
-- of the released inspection specification). Judged by code when results are entered; signed with the signer's
-- password and frozen; a signed report is never changed, only voided with a reason.

create table fai_reports (
    id              bigserial primary key,
    name            text not null unique,                 -- FAI-00001
    part_code       text not null,
    spec_id         bigint not null references inspection_specs (id),
    reason          text not null check (reason in ('new_part', 'design_change', 'new_supplier', 'process_change',
                                                     'new_location', 'lapse', 'other')),
    reason_note     text not null default '',
    serial          text not null default '',              -- the part's serial or lot number
    supplier        text not null default '',              -- who made it, when bought in
    form2           jsonb not null default '{"materials": [], "processes": [], "tests": []}',
    results         jsonb not null default '{}',           -- {no: {value, gauge_id, gauge, note, judged, why}}
    status          text not null default 'draft' check (status in ('draft', 'signed', 'voided')),
    outcome         text check (outcome in ('pass', 'fail')),
    fingerprint     text,
    created_by      text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    signed_by       text,
    signed_at       timestamptz,
    voided_by       text,
    voided_at       timestamptz,
    void_reason     text,
    check ((status = 'draft') = (signed_by is null)),
    check ((status = 'voided') = (voided_by is not null and coalesce(void_reason, '') <> '')),
    check (status = 'draft' or (outcome is not null and fingerprint is not null))
);
create index fai_reports_part on fai_reports (part_code, id desc);

create or replace function wqo_fai_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'first article reports are kept: void one with a reason';
    end if;
    if old.status <> 'draft' and (new.name, new.part_code, new.spec_id, new.reason, new.reason_note, new.serial,
            new.supplier, new.form2::text, new.results::text, new.outcome, new.fingerprint, new.signed_by,
            new.signed_at, new.created_by) is distinct from (old.name, old.part_code, old.spec_id, old.reason,
            old.reason_note, old.serial, old.supplier, old.form2::text, old.results::text, old.outcome,
            old.fingerprint, old.signed_by, old.signed_at, old.created_by) then
        raise exception 'first article report % is % and cannot change', old.name, old.status;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('signed', 'voided'))
            or (old.status = 'signed' and new.status = 'voided')) then
        raise exception 'first article report % cannot go from % to %', old.name, old.status, new.status;
    end if;
    return new;
end $$;
create trigger fai_reports_kept before update or delete on fai_reports
    for each row execute function wqo_fai_kept();

alter table char_log drop constraint char_log_kind_check;
alter table char_log add constraint char_log_kind_check check (kind in ('list', 'spec', 'fai'));
