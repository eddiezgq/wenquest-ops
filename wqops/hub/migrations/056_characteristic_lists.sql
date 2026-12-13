-- ADR-0038 step 38a: the characteristic list of a drawing, and the inspection specification made from it.
-- A list comes from Excel, QIF or WenQuest CAD; a person accepts it (frozen from then on; a new drawing revision is a
-- new list). An inspection specification says, per characteristic, how it is inspected; it is released with the
-- releaser's signature and frozen, and a change is a new version (ADR-0038 §1.3).

create table char_lists (
    id              bigserial primary key,
    part_code       text not null,
    drawing_no      text not null default '',
    drawing_rev     text not null default '',
    source          text not null check (source in ('excel', 'qif', 'json', 'wqcad')),
    file_name       text not null default '',
    doc             jsonb not null,                    -- char_rules.check output: part + characteristics with limits
    status          text not null default 'draft' check (status in ('draft', 'accepted', 'discarded')),
    fingerprint     text,
    created_by      text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    accepted_by     text,
    accepted_at     timestamptz,
    check ((status = 'accepted') = (accepted_by is not null and fingerprint is not null))
);
create index char_lists_part on char_lists (part_code, id desc);
create unique index char_lists_one_accepted on char_lists (part_code, drawing_no, drawing_rev)
    where status = 'accepted';

create or replace function wqo_char_list_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'characteristic lists are kept: discard a draft';
    end if;
    if old.status <> 'draft' and (new.part_code, new.drawing_no, new.drawing_rev, new.doc::text, new.fingerprint,
            new.accepted_by, new.accepted_at, new.source, new.created_by) is distinct from (old.part_code,
            old.drawing_no, old.drawing_rev, old.doc::text, old.fingerprint, old.accepted_by, old.accepted_at,
            old.source, old.created_by) then
        raise exception 'characteristic list % is % and cannot change', old.id, old.status;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('accepted', 'discarded'))) then
        raise exception 'characteristic list % cannot go from % to %', old.id, old.status, new.status;
    end if;
    return new;
end $$;
create trigger char_lists_kept before update or delete on char_lists
    for each row execute function wqo_char_list_kept();

create table inspection_specs (
    id              bigserial primary key,
    part_code       text not null,
    version         integer not null,
    char_list_id    bigint not null references char_lists (id),
    status          text not null default 'draft' check (status in ('draft', 'released', 'retired', 'discarded')),
    rows            jsonb not null,                    -- [{no, method, gauge, sampling, frequency, record, special}]
    note            text not null default '',
    fingerprint     text,
    created_by      text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    released_by     text,
    released_at     timestamptz,
    retired_at      timestamptz,
    unique (part_code, version),
    check ((status in ('released', 'retired')) = (released_by is not null and fingerprint is not null))
);
create unique index inspection_specs_one_released on inspection_specs (part_code) where status = 'released';
create unique index inspection_specs_one_draft on inspection_specs (part_code) where status = 'draft';

create or replace function wqo_inspection_spec_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'inspection specifications are kept: discard a draft or retire a released one';
    end if;
    if old.status <> 'draft' and (new.part_code, new.version, new.char_list_id, new.rows::text, new.note,
            new.fingerprint, new.released_by, new.released_at, new.created_by) is distinct from (old.part_code,
            old.version, old.char_list_id, old.rows::text, old.note, old.fingerprint, old.released_by,
            old.released_at, old.created_by) then
        raise exception 'inspection specification % is % and cannot change: make a new version', old.id, old.status;
    end if;
    if not (old.status = new.status or (old.status = 'draft' and new.status in ('released', 'discarded'))
            or (old.status = 'released' and new.status = 'retired')) then
        raise exception 'inspection specification % cannot go from % to %', old.id, old.status, new.status;
    end if;
    return new;
end $$;
create trigger inspection_specs_kept before update or delete on inspection_specs
    for each row execute function wqo_inspection_spec_kept();

create table char_log (
    id     bigserial primary key,
    kind   text not null check (kind in ('list', 'spec')),
    ref_id bigint not null,
    at     timestamptz not null default now(),
    email  text,
    action text not null,
    note   text not null default ''
);
create index char_log_ref on char_log (kind, ref_id, id);
create trigger char_log_append_only before update or delete on char_log
    for each row execute function wqo_append_only();
