-- Where an inspection plan's characteristics come from (ADR-0060): the specification, its revision and the words.
alter table iqc_plans add column sources jsonb;   -- {docs: [{id, number, revision}], chars: {name: {...}}}; null: typed

alter table ai_runs drop constraint ai_runs_kind_check;
alter table ai_runs add constraint ai_runs_kind_check
    check (kind in ('ask', 'brief', 'draft', 'classify', 'ledger', 'workflow', 'document', 'setup', 'cause', 'fmea',
                    'plm-impact', 'plm-names', 'plm-manual', 'form_draft', 'form_summary', 'coa', 'quote', 'plan_draft'));

create or replace function wqo_iqc_plan_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'inspection plans are kept: discard a draft or retire a plan';
    end if;
    if old.status <> 'draft' and (new.item_code, new.version, new.aql, new.characteristics::text, new.layers::text,
            new.accept::text, new.sources::text, new.fingerprint, new.enabled_by, new.enabled_at, new.created_by) is distinct from
            (old.item_code, old.version, old.aql, old.characteristics::text, old.layers::text, old.accept::text, old.sources::text,
            old.fingerprint, old.enabled_by, old.enabled_at, old.created_by) then
        raise exception 'plan % is % and cannot change: make a new version', old.id, old.status;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('enabled', 'discarded'))
            or (old.status = 'enabled' and new.status = 'retired')) then
        raise exception 'plan % cannot go from % to %', old.id, old.status, new.status;
    end if;
    return new;
end $$;
