-- Folders a company keeps its documents in (ADR-0049): pointed at in the browser, compared by content, and only what is
-- new or changed is sent. What happens in the folder never changes a document in force.
create table doc_folders (
    id         bigserial primary key,
    name       text not null unique check (name <> ''),
    created_by text not null,
    created_at timestamptz not null default now(),
    synced_by  text,
    synced_at  timestamptz,
    result     jsonb not null default '{}'       -- what the last comparison found, for everyone to see
);
alter table documents add column folder_id bigint references doc_folders (id);
create index documents_folder on documents (folder_id) where folder_id is not null;
alter table doc_imports add column folder_id bigint references doc_folders (id);
alter table doc_imports add column complete boolean not null default true;       -- false: more files are on their way
-- what follows once the text is read: '' (a person chooses), 'classify' (by the rules), 'confirm' (and the sure ones)
alter table doc_imports add column then_do text not null default '' check (then_do in ('', 'classify', 'confirm'));
