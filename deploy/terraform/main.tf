# AgentGuard Cloud control plane on a single ECS Fargate task with an EFS
# volume for the SQLite dedup store.
#
# NOT APPLIED. This file has never been run against a cloud account: no
# `terraform init`, `plan`, or `apply`. Treat it as a starting point to review,
# not as verified infrastructure.
#
# desired_count is 1 on purpose. The SQLite backend enforces first-writer-wins
# inside one database file; a second task would dedup against its own view and
# the same action could execute twice. Move to Postgres before scaling out.

terraform {
  required_version = ">= 1.5"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "name" {
  type    = string
  default = "agentguard-cloud"
}

variable "image" {
  description = "Container image built from deploy/Dockerfile."
  type        = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "vpc_id" {
  type = string
}

variable "tenants" {
  description = "Space-separated TENANT_ID:API_KEY[:admin] pairs."
  type        = string
  sensitive   = true
}

resource "aws_efs_file_system" "store" {
  creation_token = var.name
  encrypted      = true
}

resource "aws_efs_mount_target" "store" {
  for_each        = toset(var.subnet_ids)
  file_system_id  = aws_efs_file_system.store.id
  subnet_id       = each.value
  security_groups = [aws_security_group.service.id]
}

resource "aws_security_group" "service" {
  name   = "${var.name}-sg"
  vpc_id = var.vpc_id

  ingress {
    description = "Control plane HTTP, VPC-internal only."
    from_port   = 8900
    to_port     = 8900
    protocol    = "tcp"
    self        = true
  }

  ingress {
    description = "NFS to the EFS mount targets."
    from_port   = 2049
    to_port     = 2049
    protocol    = "tcp"
    self        = true
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_ssm_parameter" "tenants" {
  name  = "/${var.name}/tenants"
  type  = "SecureString"
  value = var.tenants
}

resource "aws_ecs_cluster" "this" {
  name = var.name
}

resource "aws_cloudwatch_log_group" "this" {
  name              = "/ecs/${var.name}"
  retention_in_days = 30
}

resource "aws_iam_role" "execution" {
  name = "${var.name}-execution"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "read_tenants" {
  role = aws_iam_role.execution.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["ssm:GetParameters"]
      Resource = [aws_ssm_parameter.tenants.arn]
    }]
  })
}

resource "aws_ecs_task_definition" "this" {
  family                   = var.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "512"
  memory                   = "1024"
  execution_role_arn       = aws_iam_role.execution.arn

  volume {
    name = "store"

    efs_volume_configuration {
      file_system_id     = aws_efs_file_system.store.id
      transit_encryption = "ENABLED"
    }
  }

  container_definitions = jsonencode([{
    name      = var.name
    image     = var.image
    essential = true

    portMappings = [{ containerPort = 8900, protocol = "tcp" }]

    environment = [{ name = "AGENTGUARD_DB", value = "/data/agentguard-cloud.db" }]

    secrets = [{
      name      = "AGENTGUARD_TENANTS"
      valueFrom = aws_ssm_parameter.tenants.arn
    }]

    mountPoints = [{ sourceVolume = "store", containerPath = "/data" }]

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.this.name
        awslogs-region        = var.region
        awslogs-stream-prefix = "service"
      }
    }
  }])
}

resource "aws_ecs_service" "this" {
  name            = var.name
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.this.arn
  launch_type     = "FARGATE"

  # Must stay 1 while the backend is SQLite. See the header comment.
  desired_count = 1

  deployment_maximum_percent         = 100
  deployment_minimum_healthy_percent = 0

  network_configuration {
    subnets         = var.subnet_ids
    security_groups = [aws_security_group.service.id]
  }
}

output "cluster_name" {
  value = aws_ecs_cluster.this.name
}

output "efs_file_system_id" {
  value = aws_efs_file_system.store.id
}
