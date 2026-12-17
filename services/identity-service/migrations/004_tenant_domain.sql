-- Tenant domain personalisation: a Tenant Administrator can give the portal its own domain
-- (e.g. inventory.acme.com). The domain stays "pending" until a DNS TXT record proves the tenant
-- controls it; only a verified domain is used to recognise the tenant at sign-in.
-- tenants is a Citus reference table, so a unique index keeps a domain to one tenant.
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS custom_domain VARCHAR(253);
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS domain_status VARCHAR(20) NOT NULL DEFAULT 'none';
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS domain_token VARCHAR(64);
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS domain_updated_at TIMESTAMPTZ;
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS domain_verified_at TIMESTAMPTZ;
ALTER TABLE tenants ADD CONSTRAINT tenants_domain_status_check
    CHECK (domain_status IN ('none', 'pending', 'verified'));
CREATE UNIQUE INDEX IF NOT EXISTS ux_tenants_custom_domain ON tenants (custom_domain)
    WHERE custom_domain IS NOT NULL;
