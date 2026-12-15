-- On-machine probe results from 问渠 CAM or the machine, waiting for a person before they count (ADR-0043 43d).
create table probe_results (
    id             bigserial primary key,
    item_code      text not null,
    operation      text not null default '',
    machine        text not null default '',
    lot_no         text not null default '',
    part_serial    text not null default '',
    program_sha256 text check (program_sha256 ~ '^[0-9a-f]{64}$'),
    measured_at    timestamptz not null,
    results        jsonb not null,             -- [{characteristic, value, unit, U_mm, lsl, usl, basis, verdict, why}]
    raw            text not null default '',   -- what the control wrote (macro variables, a report), kept as sent
    source         text not null default '',
    created_by     text not null,
    created_at     timestamptz not null default now(),
    status         text not null default 'pending' check (status in ('pending', 'confirmed', 'rejected')),
    decided_by     text,
    decided_at     timestamptz,
    decision_note  text not null default '',
    check ((status <> 'pending') = (decided_by is not null))
);
create index probe_results_status on probe_results (status, id desc);
create index probe_results_item on probe_results (item_code, measured_at) where status = 'confirmed';
create function wqo_probe_result_frozen() returns trigger language plpgsql as $$
begin
    if (new.results, new.raw, new.item_code, new.measured_at) is distinct from (old.results, old.raw, old.item_code, old.measured_at)
       or old.status <> 'pending' then
        raise exception 'probe results cannot be changed once received or decided';
    end if;
    return new;
end $$;
create trigger probe_results_frozen before update on probe_results
    for each row execute function wqo_probe_result_frozen();
create trigger probe_results_no_delete before delete on probe_results
    for each row execute function wqo_append_only();
