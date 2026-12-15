-- Offset proposals from 问渠 CAM, approved by a person before they count; first piece to check after a tool,
-- program or fixture change (ADR-0043 43c).
create table cam_offsets (
    id            bigserial primary key,
    item_code     text not null,
    operation     text not null default '',
    machine       text not null,
    tool          text not null,
    register      text not null,
    axis          text not null,
    delta_mm      double precision not null check (delta_mm <> 0 and abs(delta_mm) < 100),
    characteristic text not null default '',
    basis         jsonb not null default '[]',        -- the cam-record ids the proposal rests on
    checks        jsonb not null,                     -- the six checks of freecad-ai-parts ADR-0163 §6, each pass / fail / unknown
    reason        text not null default '',
    drafted_by    text not null check (drafted_by in ('rule', 'ai', 'person')),
    source        text not null default '',
    created_by    text not null,
    created_at    timestamptz not null default now(),
    status        text not null default 'pending' check (status in ('pending', 'approved', 'rejected', 'applied')),
    decided_by    text,
    decided_at    timestamptz,
    decision_note text not null default '',
    applied_record text not null default '',          -- the cam-record id written when it was put on the machine
    applied_at    timestamptz,
    check ((status in ('approved', 'applied')) <= (decided_by is not null)),
    check ((status = 'applied') = (applied_at is not null))
);
create index cam_offsets_machine on cam_offsets (machine, status, id);
create function wqo_cam_offset_frozen() returns trigger language plpgsql as $$
begin
    if (new.item_code, new.machine, new.tool, new.register, new.axis, new.delta_mm, new.checks, new.basis)
       is distinct from (old.item_code, old.machine, old.tool, old.register, old.axis, old.delta_mm, old.checks, old.basis) then
        raise exception 'an offset proposal cannot be changed: send a new one';
    end if;
    if old.status = 'pending' and new.status not in ('pending', 'approved', 'rejected')
       or old.status = 'approved' and new.status not in ('approved', 'applied')
       or old.status in ('rejected', 'applied') and new.status <> old.status then
        raise exception 'offset proposal: % cannot become %', old.status, new.status;
    end if;
    return new;
end $$;
create trigger cam_offsets_frozen before update on cam_offsets
    for each row execute function wqo_cam_offset_frozen();
create trigger cam_offsets_no_delete before delete on cam_offsets
    for each row execute function wqo_append_only();

create table first_piece_triggers (
    id          bigserial primary key,
    item_code   text not null,
    operation   text not null default '',
    machine     text not null default '',
    kind        text not null check (kind in ('tool_change', 'program_change', 'fixture_change')),
    detail      text not null default '',
    source      text not null default '',
    at          timestamptz not null default now(),
    status      text not null default 'open' check (status in ('open', 'released')),
    released_by text,
    released_at timestamptz,
    check ((status = 'released') = (released_by is not null))
);
create index first_piece_open on first_piece_triggers (item_code, operation) where status = 'open';
create trigger first_piece_triggers_no_delete before delete on first_piece_triggers
    for each row execute function wqo_append_only();

-- every first-piece result is kept: a failed one leaves the trigger open
create table first_piece_checks (
    id         bigserial primary key,
    trigger_id bigint not null references first_piece_triggers (id),
    result     text not null check (result in ('pass', 'fail')),
    note       text not null default '',
    email      text not null,
    at         timestamptz not null default now()
);
create trigger first_piece_checks_append_only before update or delete on first_piece_checks
    for each row execute function wqo_append_only();
