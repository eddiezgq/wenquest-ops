-- ADR-0041 step 41d: two more of our own systems send into the same "from machines" inbox, and nothing is written
-- until a person accepts it with their password:
-- - the learning platform (WenQuest Learn, Moodle) sends course completions (scope training:send); accepted, each
--   becomes an entry of the training register;
-- - the parts library (freecad-ai-parts) sends purchased parts with their vendor, model and sourced parameters
--   (scope parts:send); accepted, a part becomes an item and its vendor a supplier (drafts, when ERPNext keeps them).

alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft', 'training:send', 'parts:send']);
alter table integration_inbox drop constraint integration_inbox_kind_check;
alter table integration_inbox add constraint integration_inbox_kind_check
    check (kind in ('measurements', 'production_step', 'training', 'part'));
