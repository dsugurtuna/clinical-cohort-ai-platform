# ==============================================================================
# Clinical Cohort AI Platform - AWS Reference Architecture (Design Spec)
# ==============================================================================
# Design-level Terraform configuration for a Trusted Research Environment (TRE).
# Never planned or applied against a live AWS account in this repository.

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  backend "s3" {
    bucket         = "clinical-cohort-terraform-state"
    key            = "infrastructure/terraform.tfstate"
    region         = "eu-west-2"
    encrypt        = true
    dynamodb_table = "terraform-state-lock"
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "clinical-cohort"
      Environment = var.environment
      ManagedBy   = "terraform"
      Owner       = "dsugurtuna"
    }
  }
}

# ------------------------------------------------------------------------------
# Data Sources
# ------------------------------------------------------------------------------

data "aws_caller_identity" "current" {}

# ------------------------------------------------------------------------------
# VPC
# ------------------------------------------------------------------------------

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.0"

  name = "clinical-cohort-${var.environment}"
  cidr = var.vpc_cidr

  azs              = var.availability_zones
  private_subnets  = var.private_subnet_cidrs
  public_subnets   = var.public_subnet_cidrs
  database_subnets = var.database_subnet_cidrs

  enable_nat_gateway     = true
  single_nat_gateway     = var.environment != "production"
  one_nat_gateway_per_az = var.environment == "production"

  enable_dns_hostnames = true
  enable_dns_support   = true

  # VPC Flow Logs
  enable_flow_log                      = true
  create_flow_log_cloudwatch_iam_role  = true
  create_flow_log_cloudwatch_log_group = true

  # Tags for EKS
  public_subnet_tags = {
    "kubernetes.io/role/elb"                                   = 1
    "kubernetes.io/cluster/clinical-cohort-${var.environment}" = "owned"
  }

  private_subnet_tags = {
    "kubernetes.io/role/internal-elb"                          = 1
    "kubernetes.io/cluster/clinical-cohort-${var.environment}" = "owned"
  }
}

# ------------------------------------------------------------------------------
# KMS Key for Encryption
# ------------------------------------------------------------------------------

module "kms" {
  source  = "terraform-aws-modules/kms/aws"
  version = "~> 2.0"

  description             = "KMS key for Clinical Cohort AI ${var.environment}"
  enable_key_rotation     = true
  deletion_window_in_days = 30

  key_administrators = [
    data.aws_caller_identity.current.arn
  ]

  aliases = ["clinical-cohort/${var.environment}"]
}

# ------------------------------------------------------------------------------
# EKS Cluster (Private-first endpoint + KMS envelope encryption for Secrets)
# ------------------------------------------------------------------------------

module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 19.0"

  cluster_name    = "clinical-cohort-${var.environment}"
  cluster_version = "1.31"

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.private_subnets

  cluster_endpoint_private_access      = true
  cluster_endpoint_public_access       = var.eks_public_access_enabled
  cluster_endpoint_public_access_cidrs = var.eks_public_access_cidrs

  create_kms_key = false
  cluster_encryption_config = {
    provider_key_arn = module.kms.key_arn
    resources        = ["secrets"]
  }

  # Cluster Add-ons
  cluster_addons = {
    coredns = {
      most_recent = true
    }
    kube-proxy = {
      most_recent = true
    }
    vpc-cni = {
      most_recent = true
    }
    aws-ebs-csi-driver = {
      most_recent = true
    }
  }

  # CPU-only node group (no service in this repository requires GPU nodes)
  eks_managed_node_groups = {
    general = {
      name = "general-nodes"

      min_size     = var.node_group_min_size
      max_size     = var.node_group_max_size
      desired_size = var.node_group_desired_size

      instance_types = ["m5.large", "m5a.large"]
      capacity_type  = "ON_DEMAND"

      labels = {
        Environment = var.environment
        NodeType    = "general"
      }

      tags = {
        "k8s.io/cluster-autoscaler/enabled"                              = "true"
        "k8s.io/cluster-autoscaler/clinical-cohort-${var.environment}" = "owned"
      }
    }
  }

  # OIDC Provider for Service Accounts
  enable_irsa = true

  # Cluster Security Group Rules
  cluster_security_group_additional_rules = {
    ingress_nodes_ephemeral_ports_tcp = {
      description                = "Nodes on ephemeral ports"
      protocol                   = "tcp"
      from_port                  = 1025
      to_port                    = 65535
      type                       = "ingress"
      source_node_security_group = true
    }
  }
}

resource "aws_kms_grant" "eks_secrets" {
  name              = "eks-secrets-encryption-${var.environment}"
  key_id            = module.kms.key_id
  grantee_principal = module.eks.cluster_iam_role_arn
  operations        = ["Encrypt", "Decrypt", "ReEncryptFrom", "ReEncryptTo", "GenerateDataKey", "DescribeKey"]
}

# ------------------------------------------------------------------------------
# RDS PostgreSQL
# ------------------------------------------------------------------------------

module "rds" {
  source  = "terraform-aws-modules/rds/aws"
  version = "~> 6.0"

  identifier = "clinical-cohort-${var.environment}"

  engine               = "postgres"
  engine_version       = "15.8"
  family               = "postgres15"
  major_engine_version = "15"
  instance_class       = var.db_instance_class

  allocated_storage     = var.db_allocated_storage
  max_allocated_storage = var.db_max_allocated_storage

  db_name  = "clinical_cohort_db"
  username = "admin"
  port     = 5432

  # Security
  multi_az               = var.environment == "production"
  db_subnet_group_name   = module.vpc.database_subnet_group
  vpc_security_group_ids = [module.rds_security_group.security_group_id]

  # Encryption
  storage_encrypted = true
  kms_key_id        = module.kms.key_arn

  # Backup
  backup_retention_period = var.environment == "production" ? 30 : 7
  backup_window           = "03:00-04:00"
  maintenance_window      = "Mon:04:00-Mon:05:00"

  # Enhanced Monitoring
  monitoring_interval = 60
  monitoring_role_arn = aws_iam_role.rds_monitoring.arn

  # Performance Insights
  performance_insights_enabled          = true
  performance_insights_retention_period = 7

  # Protection
  deletion_protection = var.environment == "production"
  skip_final_snapshot = var.environment != "production"

  # Log DDL statements only so query literals and clinical data stay out of logs.
  parameters = [
    {
      name  = "log_statement"
      value = "ddl"
    },
    {
      name  = "log_min_duration_statement"
      value = "1000"
    }
  ]
}

# ------------------------------------------------------------------------------
# Security Groups
# ------------------------------------------------------------------------------

module "rds_security_group" {
  source  = "terraform-aws-modules/security-group/aws"
  version = "~> 5.0"

  name        = "clinical-cohort-rds-${var.environment}"
  description = "Security group for RDS PostgreSQL"
  vpc_id      = module.vpc.vpc_id

  ingress_with_source_security_group_id = [
    {
      from_port                = 5432
      to_port                  = 5432
      protocol                 = "tcp"
      description              = "PostgreSQL from EKS"
      source_security_group_id = module.eks.node_security_group_id
    }
  ]
}

# ------------------------------------------------------------------------------
# ElastiCache Redis (Encryption at rest, TLS in transit, and auth token)
# ------------------------------------------------------------------------------

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id       = "clinical-cohort-${var.environment}"
  description                = "Encrypted Redis replication group for clinical-cohort-${var.environment}"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = var.redis_node_type
  num_cache_clusters         = var.environment == "production" ? 2 : 1
  parameter_group_name       = "default.redis7"
  port                       = 6379
  automatic_failover_enabled = var.environment == "production"
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  kms_key_id                 = module.kms.key_arn
  auth_token                 = var.redis_auth_token

  subnet_group_name  = aws_elasticache_subnet_group.redis.name
  security_group_ids = [module.redis_security_group.security_group_id]

  tags = {
    Name = "clinical-cohort-redis-${var.environment}"
  }
}

resource "aws_elasticache_subnet_group" "redis" {
  name       = "clinical-cohort-redis-${var.environment}"
  subnet_ids = module.vpc.private_subnets
}

module "redis_security_group" {
  source  = "terraform-aws-modules/security-group/aws"
  version = "~> 5.0"

  name        = "clinical-cohort-redis-${var.environment}"
  description = "Security group for ElastiCache Redis"
  vpc_id      = module.vpc.vpc_id

  ingress_with_source_security_group_id = [
    {
      from_port                = 6379
      to_port                  = 6379
      protocol                 = "tcp"
      description              = "Redis from EKS"
      source_security_group_id = module.eks.node_security_group_id
    }
  ]
}

# ------------------------------------------------------------------------------
# IAM Role for RDS Monitoring
# ------------------------------------------------------------------------------

resource "aws_iam_role" "rds_monitoring" {
  name = "clinical-cohort-rds-monitoring-${var.environment}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "monitoring.rds.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "rds_monitoring" {
  role       = aws_iam_role.rds_monitoring.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonRDSEnhancedMonitoringRole"
}

# ------------------------------------------------------------------------------
# Outputs
# ------------------------------------------------------------------------------

output "vpc_id" {
  description = "VPC ID"
  value       = module.vpc.vpc_id
}

output "eks_cluster_endpoint" {
  description = "EKS cluster endpoint"
  value       = module.eks.cluster_endpoint
}

output "eks_cluster_name" {
  description = "EKS cluster name"
  value       = module.eks.cluster_name
}

output "rds_endpoint" {
  description = "RDS endpoint"
  value       = module.rds.db_instance_endpoint
}

output "redis_endpoint" {
  description = "Redis primary endpoint"
  value       = aws_elasticache_replication_group.redis.primary_endpoint_address
}
