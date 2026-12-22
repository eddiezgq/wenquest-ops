-- Documents only some people open (ADR-0055): by the shape of their number. Rules are ended, never deleted.
create table doc_access (
    id        bigserial primary key,
    shape     text not null,
    label     text not null default '',
    roles     text[] not null default '{}',
    people    text[] not null default '{}',
    reason    text not null check (reason <> ''),
    set_by    text not null,
    set_at    timestamptz not null default now(),
    ended_by  text,
    ended_at  timestamptz,
    end_reason text not null default '',
    check ((ended_at is null) = (ended_by is null))
);
create or replace function wqo_doc_access_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'access rules are kept';
    end if;
    if old.ended_at is not null or (new.shape, new.label, new.roles, new.people, new.reason, new.set_by, new.set_at)
            is distinct from (old.shape, old.label, old.roles, old.people, old.reason, old.set_by, old.set_at) then
        raise exception 'access rule % is fixed: end it and make a new one', old.id;
    end if;
    return new;
end $$;
create trigger doc_access_kept before update or delete on doc_access
    for each row execute function wqo_doc_access_kept();
