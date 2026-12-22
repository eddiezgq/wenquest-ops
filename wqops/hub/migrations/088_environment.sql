-- Temperature and humidity of the warehouse (ADR-0050): the company's limits, readings kept once by the message number
-- of the monitoring system, and one report a day that a named person signs.
create table env_settings (
    id     bigserial primary key,
    at     timestamptz not null default now(),
    email  text not null,
    reason text not null check (reason <> ''),
    config jsonb not null
);
create trigger env_settings_append_only before update or delete on env_settings
    for each row execute function wqo_append_only();

create table env_sensors (
    id        bigserial primary key,
    code      text not null unique,               -- the monitoring system's number of the sensor
    name      text not null,
    active    boolean not null default true,
    changed   text not null default '',           -- why it is not in use
    added_at  timestamptz not null default now()
);
create table env_imports (
    id         bigserial primary key,
    at         timestamptz not null default now(),
    email      text not null,
    file_name  text not null,
    sha256     text not null,
    readings   integer not null,
    new        integer not null,
    refused    jsonb not null default '[]'         -- lines that could not be read, with the reason
);
create trigger env_imports_append_only before update or delete on env_imports
    for each row execute function wqo_append_only();
create table env_readings (
    id         bigserial primary key,
    sensor_id  bigint not null references env_sensors (id),
    at         timestamptz not null,
    value      numeric not null,
    message    text not null unique,
    import_id  bigint references env_imports (id)
);
create index env_readings_at on env_readings (at, sensor_id);
create trigger env_readings_append_only before update or delete on env_readings
    for each row execute function wqo_append_only();

-- a day's report; once signed it stays, and data that arrive later and change it open the next revision
create table env_days (
    id         bigserial primary key,
    day        date not null,
    revision   integer not null default 1,
    result     text not null check (result in ('pass', 'warning', 'incomplete', 'fail', 'unknown')),
    content    jsonb not null,
    ncr_id     bigint references ncr_records (id),
    note       text not null default '',
    signed_by  text,
    signed_at  timestamptz,
    made_at    timestamptz not null default now(),
    unique (day, revision),
    check ((signed_by is null) = (signed_at is null)),
    check (signed_by is null or result in ('pass') or note <> ''),
    check (signed_by is null or result <> 'unknown'),
    check (signed_by is null or result <> 'fail' or ncr_id is not null)
);
create function wqo_env_day_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'daily reports are kept';
    end if;
    if old.signed_at is not null then
        raise exception 'the report of % is signed and stays as it is', old.day;
    end if;
    return new;
end $$;
create trigger env_days_kept before update or delete on env_days
    for each row execute function wqo_env_day_kept();
