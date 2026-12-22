-- A document approved by several people (ADR-0047): the author, the people who know the subject, and Quality; an
-- independent quality reviewer when the author is the one who approves for Quality. Off until a company switches it on.
create table doc_approval_rule (
    id      bigserial primary key,
    at      timestamptz not null default now(),
    email   text not null,
    several boolean not null,
    reason  text not null check (reason <> '')
);
create trigger doc_approval_rule_append_only before update or delete on doc_approval_rule
    for each row execute function wqo_append_only();

-- who may sign for Quality, and who is qualified to review independently; an entry ends, it is not removed
create table doc_signers (
    id          bigserial primary key,
    email       text not null,
    role        text not null check (role in ('quality', 'independent')),
    evidence    text not null check (evidence <> ''),       -- the appointment, or the record of the qualification
    valid_until date,
    added_by    text not null,
    added_at    timestamptz not null default now(),
    ended_by    text,
    ended_at    timestamptz,
    check (added_by <> email),
    check ((ended_by is null) = (ended_at is null))
);
create unique index doc_signers_one on doc_signers (email, role) where ended_at is null;
create function wqo_doc_signer_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'an entry of the signers is kept; it can only end';
    end if;
    if old.ended_at is not null or new.ended_at is null or
       (new.email, new.role, new.evidence, new.valid_until, new.added_by, new.added_at) is distinct from
       (old.email, old.role, old.evidence, old.valid_until, old.added_by, old.added_at) then
        raise exception 'an entry of the signers is kept as it is; it can only end';
    end if;
    return new;
end $$;
create trigger doc_signers_kept before update or delete on doc_signers
    for each row execute function wqo_doc_signer_kept();

alter table documents add column author text;
-- the signatures one round of approval needs; a document sent back starts a new round
create table doc_approvals (
    id          bigserial primary key,
    document_id bigint not null references documents (id),
    round       integer not null,
    role        text not null check (role in ('author', 'expert', 'quality', 'independent')),
    email       text not null,
    what        text not null default '',                    -- the expert's function; why Quality is stood in for
    signed_at   timestamptz,
    sha256      text,                                        -- the file that was signed
    unique (document_id, round, email),
    check ((signed_at is null) = (sha256 is null))
);
create index doc_approvals_person on doc_approvals (email) where signed_at is null;
create function wqo_doc_approval_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'the signatures of a document are kept';
    end if;
    if old.signed_at is not null or
       (new.document_id, new.round, new.role, new.email, new.what) is distinct from
       (old.document_id, old.round, old.role, old.email, old.what) then
        raise exception 'the signatures of a document are kept as they are';
    end if;
    return new;
end $$;
create trigger doc_approvals_kept before update or delete on doc_approvals
    for each row execute function wqo_doc_approval_kept();
