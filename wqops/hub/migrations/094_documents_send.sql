-- A computer that sends the files of a folder by itself (ADR-0056): a token that can do only that, and tokens that end.
alter table integration_tokens add column expires_at timestamptz;
alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft', 'training:send', 'parts:send',
                                               'process:send', 'chars:send', 'cam:send', 'readings:send',
                                               'documents:send']);
-- 'propose': the rules classify, the model reads what they are not sure of, and a person confirms all of it
alter table doc_imports drop constraint doc_imports_then_do_check;
alter table doc_imports add constraint doc_imports_then_do_check
    check (then_do in ('', 'classify', 'confirm', 'auto', 'propose'));
