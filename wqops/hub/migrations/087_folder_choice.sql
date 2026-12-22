-- Which parts of a folder a company leaves out (ADR-0049): paths of subfolders, remembered for the next synchronisation.
alter table doc_folders add column left_out jsonb not null default '[]';
-- 'auto': the rules classify, what agrees is confirmed, and the model reads what the rules are not sure of
alter table doc_imports drop constraint doc_imports_then_do_check;
alter table doc_imports add constraint doc_imports_then_do_check check (then_do in ('', 'classify', 'confirm', 'auto'));
