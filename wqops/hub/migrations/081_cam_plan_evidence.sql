-- ADR-0043 43e: control plan rows drafted from 问渠 CAM's operations table; an 8D links D7 to a new approved
-- version of a CAM program; a first article report keeps the CAM evidence it was signed with.
alter table control_plan_rows drop constraint control_plan_rows_origin_check;
alter table control_plan_rows add constraint control_plan_rows_origin_check
    check (origin in ('person', 'flow', 'fmea', 'spec', 'cam'));
alter table control_plans add column cam_table_id bigint references cam_operation_tables (id);

alter table eightd_writebacks drop constraint eightd_writebacks_ref_type_check;
alter table eightd_writebacks add constraint eightd_writebacks_ref_type_check
    check (ref_type in ('pfmea', 'control_plan', 'iqc_plan', 'document', 'cam_program'));

alter table fai_reports add column cam_evidence jsonb;
create or replace function wqo_fai_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'first article reports are kept: void one with a reason';
    end if;
    if (new.delta_from, new.only_nos::text) is distinct from (old.delta_from, old.only_nos::text) then
        raise exception 'first article report %: what it covers is set when it is made', old.name;
    end if;
    if old.ncr_id is not null and new.ncr_id is distinct from old.ncr_id then
        raise exception 'first article report % already has its nonconformance report', old.name;
    end if;
    if old.status <> 'draft' and (new.name, new.part_code, new.spec_id, new.reason, new.reason_note, new.serial,
            new.supplier, new.form2::text, new.results::text, new.outcome, new.fingerprint, new.signed_by,
            new.signed_at, new.created_by, new.cam_evidence::text) is distinct from (old.name, old.part_code,
            old.spec_id, old.reason, old.reason_note, old.serial, old.supplier, old.form2::text, old.results::text,
            old.outcome, old.fingerprint, old.signed_by, old.signed_at, old.created_by, old.cam_evidence::text) then
        raise exception 'first article report % is % and cannot change', old.name, old.status;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('signed', 'voided'))
            or (old.status = 'signed' and new.status = 'voided')) then
        raise exception 'first article report % cannot go from % to %', old.name, old.status, new.status;
    end if;
    return new;
end $$;
