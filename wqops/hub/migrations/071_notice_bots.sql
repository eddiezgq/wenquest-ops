-- Group chat bots for notices (ADR-0040 §4, step 40d): Microsoft Teams, Slack, WeCom, DingTalk, Feishu incoming
-- webhooks. Registered by the owner only, none by default; a bot gets the notice kinds it asks for, as a title, a
-- number and a link — never the content of a form. Every message sent or failed is recorded. A bot is revoked, not
-- deleted.
create table notice_bots (
    id          bigserial primary key,
    name        text not null,
    kind        text not null check (kind in ('teams', 'slack', 'wecom', 'dingtalk', 'feishu')),
    url         text not null,
    kinds       text[] not null default '{}',     -- notice kinds; empty: to approve, overdue and results
    created_by  text not null,
    created_at  timestamptz not null default now(),
    revoked_by  text,
    revoked_at  timestamptz
);

create table notice_bot_queue (
    id          bigserial primary key,
    bot_id      bigint not null references notice_bots (id),
    notice_id   bigint not null references notices (id),
    status      text not null default 'queued' check (status in ('queued', 'sent', 'failed')),
    attempts    integer not null default 0,
    last_status integer,
    error       text not null default '',
    sent_at     timestamptz,
    created_at  timestamptz not null default now(),
    unique (bot_id, notice_id)
);
create index notice_bot_queue_queued on notice_bot_queue (status) where status = 'queued';

create function notice_bots_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'bots are kept: revoke it';
    end if;
    if old.revoked_at is not null then
        raise exception 'bot % is revoked', old.name;
    end if;
    if (new.name, new.kind, new.url, new.kinds, new.created_by, new.created_at)
            is distinct from (old.name, old.kind, old.url, old.kinds, old.created_by, old.created_at) then
        raise exception 'bot %: revoke it and register a new one', old.name;
    end if;
    return new;
end $$;
create trigger notice_bots_kept before update or delete on notice_bots
    for each row execute function notice_bots_kept();

-- AI on forms (40d): drafting a form from a sentence, and the approver's summary, are recorded like every AI run
alter table ai_runs drop constraint ai_runs_kind_check;
alter table ai_runs add constraint ai_runs_kind_check
    check (kind in ('ask', 'brief', 'draft', 'classify', 'ledger', 'workflow', 'document', 'setup', 'cause', 'fmea',
                    'plm-impact', 'plm-names', 'plm-manual', 'form_draft', 'form_summary'));
