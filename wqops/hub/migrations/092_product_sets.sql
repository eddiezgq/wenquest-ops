-- Specifications kept chapter by chapter, seen as one product (ADR-0053); copies made for someone outside.
create table doc_set_settings (
    only_one  boolean primary key default true check (only_one),
    shape     text not null,                    -- * is the set, the last # digits the chapter
    set_by    text not null,
    set_at    timestamptz not null default now()
);
insert into doc_set_settings (shape, set_by) values ('*-C##', 'WenQuest Ops (default)');
-- a shortened copy of a document for a customer: kept beside the original, never itself the document in force
alter table documents add column copy_for text;  -- null: not a copy; '' : the name does not say for whom
update documents set copy_for = coalesce(trim(substring(original_name from '(?i)redacted?(?:\s+copy)?\s+for\s+([^._()]{1,60})')), '')
    where original_name ~* '(^|[\s_(-])redacted([\s_).-]|$)' and status in ('to_classify', 'to_review', 'confirmed');
