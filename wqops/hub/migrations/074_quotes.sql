-- Estimates and quotes (ADR-0037). The shop's rates and markups are its own data: each change is a new row, kept.
-- An estimate is a draft until a person confirms it; then it is frozen (fingerprint) and can only be marked won,
-- lost or void, and turned into ERPNext drafts (quotation, work order) that a person confirms.
create table quote_rates (
    id           bigserial primary key,
    work_center  text not null check (work_center <> ''),
    rate         numeric check (rate is null or rate >= 0),       -- per hour; null: no longer used
    email        text not null,
    at           timestamptz not null default now()
);
create table quote_settings (
    id      bigserial primary key,
    key     text not null check (key in ('material_markup', 'outside_markup', 'price_markup')),
    value   numeric check (value is null or value >= 0),           -- percent
    email   text not null,
    at      timestamptz not null default now()
);
create trigger quote_rates_append_only before update or delete on quote_rates
    for each row execute function wqo_append_only();
create trigger quote_settings_append_only before update or delete on quote_settings
    for each row execute function wqo_append_only();

create table quote_estimates (
    id              bigserial primary key,
    name            text not null unique,
    customer        text not null default '',
    item_code       text not null default '',
    part            text not null check (part <> ''),
    drawing_sha     text,
    drawing_name    text,
    quantities      integer[] not null default '{}',
    operations      jsonb not null default '[]',
    materials       jsonb not null default '[]',
    outside         jsonb not null default '[]',
    note            text not null default '',
    status          text not null default 'draft' check (status in ('draft', 'confirmed', 'won', 'lost', 'void')),
    fingerprint     text,
    priced          jsonb,                          -- the prices as confirmed
    confirmed_by    text,
    confirmed_at    timestamptz,
    quotation_draft bigint references erp_drafts (id),
    work_order_draft bigint references erp_drafts (id),
    ai_runs         bigint[] not null default '{}',
    created_by      text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    check (status = 'draft' or (fingerprint is not null and confirmed_by is not null and priced is not null))
);

create function quote_estimate_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'estimates are kept: void it';
    end if;
    if old.status <> 'draft' and (new.customer, new.item_code, new.part, new.quantities, new.operations,
            new.materials, new.outside, new.fingerprint, new.priced, new.confirmed_by, new.confirmed_at)
            is distinct from (old.customer, old.item_code, old.part, old.quantities, old.operations, old.materials,
            old.outside, old.fingerprint, old.priced, old.confirmed_by, old.confirmed_at) then
        raise exception 'estimate % is confirmed: it is kept as it is', old.name;
    end if;
    if old.status in ('lost', 'void') and new.status <> old.status then
        raise exception 'estimate % is %', old.name, old.status;
    end if;
    return new;
end $$;
create trigger quote_estimates_kept before update or delete on quote_estimates
    for each row execute function quote_estimate_kept();

create table quote_log (
    id          bigserial primary key,
    estimate_id bigint references quote_estimates (id),
    email       text,
    action      text not null,
    note        text not null default '',
    at          timestamptz not null default now()
);
create trigger quote_log_append_only before update or delete on quote_log
    for each row execute function wqo_append_only();

alter table ai_runs drop constraint ai_runs_kind_check;
alter table ai_runs add constraint ai_runs_kind_check
    check (kind in ('ask', 'brief', 'draft', 'classify', 'ledger', 'workflow', 'document', 'setup', 'cause', 'fmea',
                    'plm-impact', 'plm-names', 'plm-manual', 'form_draft', 'form_summary', 'coa', 'quote'));
