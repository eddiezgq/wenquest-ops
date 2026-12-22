-- The company's own document numbers (ADR-0045): the shapes its numbers take ("####-F##"), where the version stands
-- (".##") and what kind of document each shape is. Read from file names, title blocks and page footers.
create table doc_number_formats (
    id         bigserial primary key,
    shape      text not null unique check (shape <> ''),
    version    text not null default '',
    doc_type   text not null,
    updated_by text not null,
    updated_at timestamptz not null default now()
);
-- the number as the file says it: {"file": .., "cover": .., "footer": {number: pages}}
alter table documents add column number_marks jsonb not null default '{}';
