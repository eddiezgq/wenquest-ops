-- Why a document was reviewed, and the record behind it (ADR-0057): the interval, or something that happened.
alter table doc_reviews add column why text not null default 'periodic'
    check (why in ('periodic', 'capa', 'audit', 'change', 'regulatory', 'complaint'));
alter table doc_reviews add column reference text not null default '';
alter table doc_reviews add constraint doc_reviews_reference_check check (why = 'periodic' or reference <> '');
create or replace function wqo_doc_review_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'document reviews are kept';
    end if;
    if old.status <> 'submitted' or (new.document_id, new.outcome, new.note, new.revision_id, new.next_due,
            new.reviewed_by, new.reviewed_on, new.why, new.reference) is distinct from (old.document_id, old.outcome,
            old.note, old.revision_id, old.next_due, old.reviewed_by, old.reviewed_on, old.why, old.reference) then
        raise exception 'review % is decided or its content is fixed', old.id;
    end if;
    return new;
end $$;
