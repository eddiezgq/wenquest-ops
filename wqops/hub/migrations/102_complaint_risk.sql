-- Complaints by the company's own risk table, and reports by recipient (ADR-0067).

create table complaint_settings (
    only_one   boolean primary key default true check (only_one),
    risk       jsonb,                              -- {severity, likelihood, levels, cells}; null: no risk asked
    ask_device boolean not null default false,     -- ask first whether the product is legally a medical device
    recipients jsonb not null default '[]',        -- who a report can go to
    set_by     text not null,
    set_at     timestamptz not null default now()
);

alter table complaints
    add column risk_severity   integer,            -- place in the table's rows and columns, from 1
    add column risk_likelihood integer,
    add column risk_level      text,               -- looked up, never entered
    add column risk_rule       text check (risk_rule in ('capa', 'reason', 'none')),
    add column no_capa_reason  text not null default '',
    add column q_device        text check (q_device in ('yes', 'no')),
    add column report_to       jsonb not null default '[]',
    add column reports         jsonb not null default '{}';   -- {recipient: {ref, on}}

-- a product that is legally no medical device needs no answers to the three questions, and is not reported as one
alter table complaints drop constraint complaints_check;
alter table complaints add constraint complaints_assessed_answered check (
    status not in ('assessed', 'closed') or (reportable is not null and reportable_reason <> ''
        and assessed_by is not null and assessed_at is not null
        and ((q_device is not distinct from 'no' and not reportable)
             or (q_harm is not null and q_malfunction is not null and q_recall is not null))));
alter table complaints add constraint complaints_risk_followed check (
    status <> 'closed' or risk_rule is null or risk_rule = 'none' or capa_id is not null
    or (risk_rule = 'reason' and no_capa_reason <> ''));

create function wqo_complaint_decided_kept() returns trigger language plpgsql as $$
begin
    if old.status = 'assessed' and (new.risk_severity, new.risk_likelihood, new.risk_level, new.risk_rule, new.q_device,
            new.report_to) is distinct from (old.risk_severity, old.risk_likelihood, old.risk_level, old.risk_rule,
            old.q_device, old.report_to) then
        raise exception 'complaint % is assessed: its risk and who it is reported to are fixed', old.name;
    end if;
    return new;
end $$;
create trigger complaints_decided_kept before update on complaints
    for each row execute function wqo_complaint_decided_kept();
