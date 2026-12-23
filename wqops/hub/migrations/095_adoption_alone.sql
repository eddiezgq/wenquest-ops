-- One person confirmed the documents and signs that they are in force (ADR-0046 supplement): said and kept.
alter table doc_adoptions add column alone text not null default '';
