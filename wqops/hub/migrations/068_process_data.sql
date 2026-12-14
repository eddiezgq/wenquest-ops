-- ADR-0042 step 42e (§5): data that is more than pass / fail.
-- Curves (force-displacement, torque-angle, press-fit) come as their sample points and are judged by code against the
-- windows Quality set for the item, operation and kind of curve; the raw points are kept. Process parameters
-- (temperature, pressure, speed ...) come per lot or per piece. Both are raw data from machines: they change no
-- record, release nothing and are never edited. Each new parameter value is checked at once with the Western Electric
-- rules against the baseline of its series; a signal is recorded, sent as an event (and so to registered receivers)
-- and names the machine and tool; whether to stop the line is a person's decision, recorded with the signal.

create table curve_windows (
    id          bigserial primary key,
    item_code   text not null check (item_code <> ''),
    operation   text not null check (operation <> ''),
    kind        text not null check (kind <> ''),
    x_name      text not null default '',
    y_name      text not null default '',
    windows     jsonb not null,
    email       text not null,
    at          timestamptz not null default now(),
    retired_at  timestamptz,
    retired_by  text
);
create unique index curve_windows_current on curve_windows (item_code, operation, kind) where retired_at is null;
create or replace function wqo_curve_windows_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'curve windows are kept: set new ones';
    end if;
    if old.retired_at is not null or (to_jsonb(new) - 'retired_at' - 'retired_by')
            is distinct from (to_jsonb(old) - 'retired_at' - 'retired_by') then
        raise exception 'curve windows are fixed once set: set new ones';
    end if;
    return new;
end $$;
create trigger curve_windows_kept before update or delete on curve_windows
    for each row execute function wqo_curve_windows_kept();

create table process_curves (
    id          bigserial primary key,
    item_code   text not null,
    lot_no      text not null default '',
    serial      text not null default '',
    operation   text not null,
    machine     text not null default '',
    tool        text not null default '',
    kind        text not null,
    x_name      text not null default '',
    y_name      text not null default '',
    points      jsonb not null,
    window_id   bigint references curve_windows (id),
    result      text not null check (result in ('pass', 'fail', 'unknown')),
    details     jsonb not null default '[]',
    token_id    bigint references integration_tokens (id),
    measured_at timestamptz not null,
    received_at timestamptz not null default now()
);
create index process_curves_item on process_curves (item_code, operation, id);
create trigger process_curves_append_only before update or delete on process_curves
    for each row execute function wqo_append_only();

create table process_params (
    id          bigserial primary key,
    item_code   text not null,
    lot_no      text not null default '',
    serial      text not null default '',
    operation   text not null,
    machine     text not null default '',
    tool        text not null default '',
    name        text not null,
    value       double precision not null,
    unit        text not null default '',
    token_id    bigint references integration_tokens (id),
    measured_at timestamptz not null,
    received_at timestamptz not null default now()
);
create index process_params_series on process_params (item_code, operation, name, measured_at, id);
create trigger process_params_append_only before update or delete on process_params
    for each row execute function wqo_append_only();

-- the center and sigma a series is judged against: the first 25 values (auto), or set by a person
create table spc_baselines (
    id          bigserial primary key,
    item_code   text not null,
    operation   text not null,
    name        text not null,
    center      double precision not null,
    sigma       double precision not null check (sigma > 0),
    n           integer not null,
    source      text not null check (source in ('auto', 'person')),
    email       text,
    at          timestamptz not null default now(),
    retired_at  timestamptz
);
create unique index spc_baselines_current on spc_baselines (item_code, operation, name) where retired_at is null;

create table spc_signals (
    id          bigserial primary key,
    item_code   text not null,
    operation   text not null,
    name        text not null,
    param_id    bigint not null references process_params (id),
    rule        integer not null check (rule between 1 and 4),
    text        text not null,
    center      double precision not null,
    sigma       double precision not null,
    machine     text not null default '',
    tool        text not null default '',
    lot_no      text not null default '',
    at          timestamptz not null default now(),
    decision    text check (decision in ('stopped', 'continued')),
    decided_by  text,
    decided_at  timestamptz,
    note        text not null default '',
    check ((decision is null) = (decided_by is null))
);
create index spc_signals_open on spc_signals (decision, id);
create or replace function wqo_spc_signal_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'signals are kept';
    end if;
    if old.decision is not null or (to_jsonb(new) - 'decision' - 'decided_by' - 'decided_at' - 'note')
            is distinct from (to_jsonb(old) - 'decision' - 'decided_by' - 'decided_at' - 'note') then
        raise exception 'signal %: only the decision is written, once', old.id;
    end if;
    return new;
end $$;
create trigger spc_signals_kept before update or delete on spc_signals
    for each row execute function wqo_spc_signal_kept();

alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft', 'training:send', 'parts:send',
                                               'process:send']);
