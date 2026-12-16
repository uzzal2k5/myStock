variable "name" {
  description = "Name prefix for all resources"
  type        = string
  default     = "it-inventory"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string
}

variable "region" {
  description = "AWS region"
  type        = string
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "azs" {
  description = "Three availability zones in the region"
  type        = list(string)
}

variable "eks_version" {
  type    = string
  default = "1.30"
}

variable "node_instance_types" {
  type    = list(string)
  default = ["m6i.large"]
}

variable "db_instance_class" {
  description = "RDS PostgreSQL instance class (one instance hosts the per-service databases)"
  type        = string
  default     = "db.r6g.large"
}

variable "db_allocated_storage" {
  type    = number
  default = 100
}

variable "redis_node_type" {
  type    = string
  default = "cache.r6g.large"
}

variable "search_instance_type" {
  type    = string
  default = "r6g.large.search"
}
