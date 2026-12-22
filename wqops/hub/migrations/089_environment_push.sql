-- Readings the monitoring system sends by itself (ADR-0050): the moment a reading leaves the limits people are told,
-- once for each sensor, day and level; the day's report picks the investigation up.
create table env_alarms (
    id         bigserial primary key,
    day        date not null,
    sensor_id  bigint not null references env_sensors (id),
    level      text not null check (level in ('warning', 'fail')),
    at         timestamptz not null,
    value      numeric not null,
    ncr_id     bigint references ncr_records (id),
    raised_at  timestamptz not null default now(),
    unique (day, sensor_id, level)
);
create trigger env_alarms_append_only before update or delete on env_alarms
    for each row execute function wqo_append_only();
-- the monitoring system writes a sensor's name with or without its number: kept without, shown with
update env_sensors set name = left(name, length(name) - length(code) - 3) where name like '% (' || code || ')';
alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft', 'training:send', 'parts:send',
                                               'process:send', 'chars:send', 'cam:send', 'readings:send']);
