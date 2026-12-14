-- ADR-0041 step 41b: an MCP server (Model Context Protocol) so a company's AI agents can look things up and draft.
-- An MCP connection is an access token with the scopes mcp:read and / or mcp:draft that acts for one person: its
-- tools are what that person may do, and drafts go to that person's drafts to be confirmed by a person, as with any
-- AI draft. Nothing an agent does writes records.

alter table integration_tokens drop constraint integration_tokens_scopes_check;
alter table integration_tokens add constraint integration_tokens_scopes_check
    check (scopes <> '{}' and scopes <@ array['measurements:send', 'production:send', 'events:read', 'plm:send',
                                               'mcp:read', 'mcp:draft']);
alter table integration_tokens add column acts_for text;
alter table integration_tokens add constraint integration_tokens_mcp_person
    check ((acts_for is not null) = (scopes && array['mcp:read', 'mcp:draft']));

create or replace function wqo_integration_token_kept() returns trigger language plpgsql as $$
begin
    if tg_op = 'DELETE' then
        raise exception 'access tokens are kept: revoke it';
    end if;
    if (new.name, new.scopes, new.token_hash, new.prefix, new.created_by, new.created_at, new.acts_for)
            is distinct from (old.name, old.scopes, old.token_hash, old.prefix, old.created_by, old.created_at,
                              old.acts_for)
            or (old.revoked_at is not null and (new.revoked_by, new.revoked_at, new.revoke_note)
                is distinct from (old.revoked_by, old.revoked_at, old.revoke_note)) then
        raise exception 'access token % cannot change: revoke it and make a new one', old.id;
    end if;
    return new;
end $$;
