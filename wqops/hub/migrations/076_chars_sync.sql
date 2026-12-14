-- 问渠 CAD sends a drawing's characteristic list and reads back the first-article results (ADR-0038 38c).
alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft', 'training:send', 'parts:send',
                                               'process:send', 'chars:send']);
