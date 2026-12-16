# Terraform (AWS skeleton)

Creates the shared platform: VPC, private EKS cluster, PostgreSQL 16 (RDS), Redis
(ElastiCache, TLS + auth), OpenSearch, a KMS key for the Credential Vault and one
Secrets Manager secret per service.

```bash
terraform init
terraform plan -var-file=environments.example.tfvars
```

After apply:

1. Run `../docker/init-databases.sql` against the RDS instance to create the per-service
   databases and non-superuser, non-`BYPASSRLS` roles.
2. Fill each Secrets Manager secret with the keys listed in
   `../kubernetes/<service>/secret.example.yaml` and sync them into the cluster
   (External Secrets Operator) as `<service>-secrets`.
3. `kubectl apply -k ../kubernetes`.

RDS has no Citus extension; the migrations skip distribution when Citus is absent and
keep row-level security. See the note at the top of `main.tf` for sharded options.
