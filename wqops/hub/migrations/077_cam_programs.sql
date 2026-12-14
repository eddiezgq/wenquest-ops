-- Controlled CAM programs, the program a lot ran with, and the check at the machine before running (ADR-0043 43a).
-- A program's identity is the SHA-256 of its canonical text (freecad-ai-parts ADR-0163 §5).
create table cam_programs (
    id             bigserial primary key,
    item_code      text not null,
    program_no     text not null,
    operation      text not null default '',
    drawing_no     text not null default '',
    drawing_rev    text not null default '',
    cam_version    text not null default '',
    post           text not null default '',
    fingerprint    text not null default '',     -- the simulation fingerprint printed on the process sheet
    program_sha256 text not null check (program_sha256 ~ '^[0-9a-f]{64}$'),
    text           text not null,                -- the canonical text: the controlled copy
    lines          integer not null,
    note           text not null default '',
    source         text not null default '',     -- the token that sent it, or the person who uploaded it
    created_by     text not null,
    created_at     timestamptz not null default now(),
    status         text not null default 'pending'
                   check (status in ('pending', 'approved', 'rejected', 'superseded')),
    decided_by     text,
    decided_at     timestamptz,
    decision_note  text not null default '',
    unique (item_code, program_no, program_sha256)
);
-- one approved version per item and program number
create unique index cam_programs_approved on cam_programs (item_code, program_no) where status = 'approved';
create index cam_programs_hash on cam_programs (program_sha256);

-- the text of a program never changes once received; only its status moves on
create function wqo_cam_program_frozen() returns trigger language plpgsql as $$
begin
    if new.text is distinct from old.text or new.program_sha256 is distinct from old.program_sha256
       or new.item_code is distinct from old.item_code or new.program_no is distinct from old.program_no then
        raise exception 'a received program cannot be changed: send a new version';
    end if;
    return new;
end $$;
create trigger cam_programs_frozen before update on cam_programs
    for each row execute function wqo_cam_program_frozen();
create trigger cam_programs_no_delete before delete on cam_programs
    for each row execute function wqo_append_only();

-- what happened to each program: received, approved, superseded, sent back
create table cam_program_events (
    id         bigserial primary key,
    program_id bigint not null references cam_programs (id),
    email      text,
    action     text not null check (action in ('received', 'approved', 'superseded', 'rejected')),
    note       text not null default '',
    at         timestamptz not null default now()
);
create index cam_program_events_program on cam_program_events (program_id, id);
create trigger cam_program_events_append_only before update or delete on cam_program_events
    for each row execute function wqo_append_only();

-- every check at the machine is kept: what was read, what was approved, the result
create table cam_program_checks (
    id            bigserial primary key,
    item_code     text not null,
    program_no    text not null,
    lot_no        text not null default '',
    machine       text not null default '',
    read_sha256   text check (read_sha256 ~ '^[0-9a-f]{64}$'),
    program_id    bigint references cam_programs (id),   -- the approved version compared with, if any
    result        text not null check (result in ('pass', 'fail', 'unknown')),
    reason        text not null,
    source        text not null default '',              -- person or token
    at            timestamptz not null default now()
);
create index cam_program_checks_at on cam_program_checks (id desc);
create trigger cam_program_checks_append_only before update or delete on cam_program_checks
    for each row execute function wqo_append_only();

-- a work report may say which program the lot ran with
alter table work_reports add column program_sha256 text check (program_sha256 ~ '^[0-9a-f]{64}$');

alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft', 'training:send', 'parts:send',
                                               'process:send', 'chars:send', 'cam:send']);
