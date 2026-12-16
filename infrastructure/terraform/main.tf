# Platform skeleton: VPC, EKS, PostgreSQL, Redis, OpenSearch and the KMS key used by the
# Credential Vault for envelope encryption. Application workloads are deployed with the
# manifests in ../kubernetes.
#
# Citus: Amazon RDS does not ship the Citus extension. The migrations distribute tables
# when Citus is present and fall back to plain PostgreSQL + RLS when it is not, so RDS
# works as-is. For horizontal sharding use Azure Cosmos DB for PostgreSQL or a
# self-managed Citus cluster and point DATABASE_URL at its coordinator.

locals {
  prefix = "${var.name}-${var.environment}"
  services = [
    "identity", "inventory", "vault", "procurement", "operations", "communication", "system",
  ]
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.8"

  name             = local.prefix
  cidr             = var.vpc_cidr
  azs              = var.azs
  private_subnets  = [for i, _ in var.azs : cidrsubnet(var.vpc_cidr, 4, i)]
  public_subnets   = [for i, _ in var.azs : cidrsubnet(var.vpc_cidr, 8, 48 + i)]
  database_subnets = [for i, _ in var.azs : cidrsubnet(var.vpc_cidr, 8, 64 + i)]

  enable_nat_gateway           = true
  single_nat_gateway           = var.environment != "prod"
  create_database_subnet_group = true

  private_subnet_tags = { "kubernetes.io/role/internal-elb" = 1 }
  public_subnet_tags  = { "kubernetes.io/role/elb" = 1 }
}

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 20.20"

  cluster_name    = local.prefix
  cluster_version = var.eks_version
  vpc_id          = module.vpc.vpc_id
  subnet_ids      = module.vpc.private_subnets

  cluster_endpoint_public_access           = false
  enable_cluster_creator_admin_permissions = true

  eks_managed_node_groups = {
    default = {
      instance_types = var.node_instance_types
      min_size       = 2
      max_size       = 6
      desired_size   = 3
    }
  }
}

# ---- Envelope-encryption master key for the Credential Vault (VAULT_KEY_PROVIDER=aws-kms)
resource "aws_kms_key" "vault" {
  description             = "${local.prefix} credential vault master key"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_kms_alias" "vault" {
  name          = "alias/${local.prefix}-vault"
  target_key_id = aws_kms_key.vault.key_id
}

# ---- PostgreSQL (database-per-service on one instance; roles created by init SQL)
resource "aws_security_group" "data" {
  name   = "${local.prefix}-data"
  vpc_id = module.vpc.vpc_id

  ingress {
    description     = "PostgreSQL from EKS nodes"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [module.eks.node_security_group_id]
  }
  ingress {
    description     = "Redis from EKS nodes"
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [module.eks.node_security_group_id]
  }
  ingress {
    description     = "OpenSearch from EKS nodes"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [module.eks.node_security_group_id]
  }
}

resource "aws_db_parameter_group" "postgres" {
  name   = "${local.prefix}-pg16"
  family = "postgres16"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
}

resource "aws_db_instance" "postgres" {
  identifier                   = "${local.prefix}-pg"
  engine                       = "postgres"
  engine_version               = "16"
  instance_class               = var.db_instance_class
  allocated_storage            = var.db_allocated_storage
  storage_encrypted            = true
  username                     = "platform_admin"
  manage_master_user_password  = true
  db_subnet_group_name         = module.vpc.database_subnet_group_name
  vpc_security_group_ids       = [aws_security_group.data.id]
  parameter_group_name         = aws_db_parameter_group.postgres.name
  multi_az                     = var.environment == "prod"
  backup_retention_period      = 14
  deletion_protection          = var.environment == "prod"
  skip_final_snapshot          = var.environment != "prod"
  final_snapshot_identifier    = "${local.prefix}-pg-final"
  performance_insights_enabled = true
}

# ---- Redis (counters, permission versions, event streams, settings cache)
resource "aws_elasticache_subnet_group" "redis" {
  name       = "${local.prefix}-redis"
  subnet_ids = module.vpc.private_subnets
}

resource "random_password" "redis_auth" {
  length  = 48
  special = false
}

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id       = "${local.prefix}-redis"
  description                = "${local.prefix} redis"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = var.redis_node_type
  num_cache_clusters         = var.environment == "prod" ? 2 : 1
  automatic_failover_enabled = var.environment == "prod"
  subnet_group_name          = aws_elasticache_subnet_group.redis.name
  security_group_ids         = [aws_security_group.data.id]
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  auth_token                 = random_password.redis_auth.result
}

# ---- OpenSearch (global search; Elasticsearch API compatible)
resource "aws_opensearch_domain" "search" {
  domain_name    = substr(replace("${local.prefix}-search", "_", "-"), 0, 28)
  engine_version = "OpenSearch_2.13"

  cluster_config {
    instance_type          = var.search_instance_type
    instance_count         = var.environment == "prod" ? 3 : 1
    zone_awareness_enabled = var.environment == "prod"
  }
  ebs_options {
    ebs_enabled = true
    volume_size = 50
  }
  vpc_options {
    subnet_ids         = var.environment == "prod" ? module.vpc.private_subnets : [module.vpc.private_subnets[0]]
    security_group_ids = [aws_security_group.data.id]
  }
  encrypt_at_rest {
    enabled = true
  }
  node_to_node_encryption {
    enabled = true
  }
  domain_endpoint_options {
    enforce_https       = true
    tls_security_policy = "Policy-Min-TLS-1-2-2019-07"
  }
}

# ---- Application secrets placeholders (values set out-of-band, then synced into
# Kubernetes with External Secrets Operator)
resource "aws_secretsmanager_secret" "service" {
  for_each = toset(local.services)
  name     = "${local.prefix}/${each.key}"
}
