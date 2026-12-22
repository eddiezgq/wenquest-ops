-- Reading before a revision takes effect, refreshers, and the training matrix (ADR-0052).
alter table doc_type_settings add column read_first boolean not null default false;
alter table documents add column held_since date;                         -- its day came, readers are still open
alter table documents add column refresh_months integer check (refresh_months between 1 and 120);
alter table documents add column risk_category text not null default '';  -- the company's own words
alter table documents add column owning_dept text not null default '';
alter table documents add column old_number text not null default '';

-- a refresher is a further round of the same revision; what was read before this system is recorded as such
alter table doc_training add column round integer not null default 1 check (round >= 1);
alter table doc_training drop constraint doc_training_document_id_email_key;
alter table doc_training add constraint doc_training_round_key unique (document_id, email, round);
create unique index doc_training_one_open on doc_training (document_id, email) where status = 'pending';
alter table doc_training drop constraint doc_training_status_check;
alter table doc_training add constraint doc_training_status_check
    check (status in ('pending', 'acknowledged', 'waived', 'superseded', 'recorded'));
alter table doc_training add constraint doc_training_recorded_check
    check (status <> 'recorded' or (done_by is not null and note <> ''));
