-- A recall of goods sold as they were bought (ADR-0064): its lots are item and lot number, not production records.
alter table recalls add column lots jsonb not null default '[]' check (jsonb_typeof(lots) = 'array');

create function wqo_recall_lots_kept() returns trigger language plpgsql as $$
begin
    if old.status <> 'draft' and new.lots::text is distinct from old.lots::text then
        raise exception 'recall % is open: its lots are fixed', old.name;
    end if;
    if new.status <> old.status and new.status = 'open' and new.lots::text is distinct from old.lots::text then
        raise exception 'recall % is opened with the lots it was drafted with', old.name;
    end if;
    return new;
end $$;
create trigger recalls_lots_kept before update on recalls for each row execute function wqo_recall_lots_kept();

-- the first page and the hidden menu items (ADR-0063)
alter table overview_settings drop constraint overview_settings_key_check;
alter table overview_settings add constraint overview_settings_key_check
    check (key in ('thresholds', 'visitor_mode', 'home', 'hidden'));
