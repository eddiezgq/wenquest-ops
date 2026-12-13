-- ADR-0038 §1.7 and §1.9: a failed first article opens a nonconformance report (a person confirms it); a first article
-- after a drawing revision can cover only the characteristics that changed (a delta first article).
alter table fai_reports add column ncr_id bigint references ncr_records (id);
alter table fai_reports add column delta_from bigint references char_lists (id);   -- the list before the revision
alter table fai_reports add column only_nos jsonb;                                  -- the characteristics it covers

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
