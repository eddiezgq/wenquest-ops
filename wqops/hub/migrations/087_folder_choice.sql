-- Which parts of a folder a company leaves out (ADR-0049): paths of subfolders, remembered for the next synchronisation.
alter table doc_folders add column left_out jsonb not null default '[]';
