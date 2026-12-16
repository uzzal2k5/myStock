output "eks_cluster_name" {
  value = module.eks.cluster_name
}

output "postgres_endpoint" {
  value = aws_db_instance.postgres.endpoint
}

output "postgres_master_secret_arn" {
  value = aws_db_instance.postgres.master_user_secret[0].secret_arn
}

output "redis_primary_endpoint" {
  value = aws_elasticache_replication_group.redis.primary_endpoint_address
}

output "redis_auth_token" {
  value     = random_password.redis_auth.result
  sensitive = true
}

output "opensearch_endpoint" {
  value = aws_opensearch_domain.search.endpoint
}

output "vault_kms_key_arn" {
  description = "Set as VAULT_KMS_KEY_ID with VAULT_KEY_PROVIDER=aws-kms"
  value       = aws_kms_key.vault.arn
}

output "service_secret_arns" {
  value = { for k, s in aws_secretsmanager_secret.service : k => s.arn }
}
