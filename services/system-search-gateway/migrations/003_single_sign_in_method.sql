-- Sign-in configuration: one SSO provider per tenant and at most one enabled sign-in method.
-- Backfill across every tenant: RLS is FORCEd for the owner, so lift it only for these statements.
ALTER TABLE tenant_settings NO FORCE ROW LEVEL SECURITY;

-- 1. auth_sso used to hold several providers as "<provider>.<key>". Keep one per tenant (the
--    enabled one, else the first by name) as plain keys plus provider=<name>; drop the rest.
CREATE TEMP TABLE sso_choice ON COMMIT DROP AS
SELECT DISTINCT ON (tenant_id) tenant_id, split_part(config_key, '.', 1) AS provider
FROM tenant_settings
WHERE category = 'auth_sso' AND config_key LIKE '%.%'
ORDER BY tenant_id, (split_part(config_key, '.', 2) = 'enabled' AND lower(config_value) = 'true') DESC, config_key;

DELETE FROM tenant_settings s USING sso_choice c
WHERE s.tenant_id = c.tenant_id AND s.category = 'auth_sso' AND s.config_key NOT LIKE '%.%';

UPDATE tenant_settings s SET config_key = split_part(s.config_key, '.', 2), updated_at = NOW()
FROM sso_choice c
WHERE s.tenant_id = c.tenant_id AND s.category = 'auth_sso' AND s.config_key LIKE c.provider || '.%';

DELETE FROM tenant_settings WHERE category = 'auth_sso' AND config_key LIKE '%.%';

INSERT INTO tenant_settings (tenant_id, setting_id, category, config_key, config_value, is_secret)
SELECT tenant_id, gen_random_uuid(), 'auth_sso', 'provider', left(provider, 40), FALSE FROM sso_choice
ON CONFLICT (tenant_id, category, config_key) DO NOTHING;

-- 2. Only one sign-in method may be enabled: keep AD, then LDAP, then SSO.
UPDATE tenant_settings s SET config_value = 'false', updated_at = NOW()
WHERE s.config_key = 'enabled' AND lower(s.config_value) = 'true'
  AND s.category IN ('auth_ldap', 'auth_sso')
  AND EXISTS (
      SELECT 1 FROM tenant_settings o
      WHERE o.tenant_id = s.tenant_id AND o.config_key = 'enabled' AND lower(o.config_value) = 'true'
        AND o.category IN ('auth_ad', 'auth_ldap')
        AND (o.category = 'auth_ad' OR s.category = 'auth_sso')
        AND o.category <> s.category);

ALTER TABLE tenant_settings FORCE ROW LEVEL SECURITY;
