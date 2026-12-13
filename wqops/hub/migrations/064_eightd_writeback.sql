-- ADR-0042 step 42d (part 2): an 8D closes only when D7 says, for each controlled document that keeps the problem
-- from coming back, what was changed: the PFMEA, the control plan, error proofing, inspection frequency, the work
-- instruction and the CAM process template. Each either links to the issued new version, or says why it is not changed
-- and someone else signs that reason. The links are checked by code when the 8D is completed: the new control plan
-- really checks something more or less often, the new PFMEA really re-rated occurrence or detection.

create table eightd_writebacks (
    id             bigserial primary key,
    ncr_id         bigint not null references ncr_records (id),
    kind           text not null check (kind in ('pfmea', 'control_plan', 'error_proofing', 'inspection_frequency',
                                                 'work_instruction', 'cam_template')),
    ref_type       text check (ref_type in ('pfmea', 'control_plan', 'iqc_plan', 'document')),
    ref_id         bigint,                     -- the version linked: fmea_files, control_plans, iqc_plans, documents
    ref_label      text not null default '',   -- as shown, e.g. "CP-00001 v2"
    reason         text,                       -- why it is not changed
    email          text not null,
    at             timestamptz not null default now(),
    confirmed_by   text,                       -- someone else signs the reason
    confirmed_at   timestamptz,
    unique (ncr_id, kind),
    check ((ref_type is null) = (ref_id is null)),
    check ((ref_type is null) = (reason is not null)),
    check (reason is null or reason <> ''),
    check (confirmed_by is null or (reason is not null and confirmed_by <> email and confirmed_at is not null))
);

create or replace function wqo_writeback_open() returns trigger language plpgsql as $$
begin
    if exists (select 1 from eightd where ncr_id = (case when tg_op = 'DELETE' then old.ncr_id else new.ncr_id end)
               and complete) then
        raise exception 'the 8D is complete: its write-back is fixed';
    end if;
    return case when tg_op = 'DELETE' then old else new end;
end $$;
create trigger eightd_writebacks_open before insert or update or delete on eightd_writebacks
    for each row execute function wqo_writeback_open();
