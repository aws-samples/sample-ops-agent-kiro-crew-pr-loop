# Demo Agent Space in the account named by var.aws_profile. It monitors only
# that account (AccountType monitor, AccountId = current account). The roles
# are modeled on the trust and managed policies AWS documents for Agent
# Spaces; the Agent Space and its account association are created through a
# CloudFormation stack so they carry the provider default tags and are
# removed by the same terraform destroy.

data "aws_caller_identity" "current" {
  lifecycle {
    postcondition {
      condition     = var.expected_account_id == "" || self.account_id == var.expected_account_id
      error_message = "The AWS credentials are for a different account than expected_account_id. Check aws_profile, TF_WORKSPACE and the -var-file."
    }
  }
}

data "aws_partition" "current" {}

locals {
  account_id       = data.aws_caller_identity.current.account_id
  partition        = data.aws_partition.current.partition
  agent_space_arns = "arn:${local.partition}:aidevops:${var.region}:${local.account_id}:agentspace/*"
}

# Role the Ops Agent service assumes to read resources in this account.
resource "aws_iam_role" "agent_space_monitor" {
  name        = "${var.agent_space_name}-monitor"
  description = "Ops Agent monitor role for Agent Space ${var.agent_space_name}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "aidevops.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = {
          StringEquals = { "aws:SourceAccount" = local.account_id }
          ArnLike      = { "aws:SourceArn" = local.agent_space_arns }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "agent_space_monitor" {
  role       = aws_iam_role.agent_space_monitor.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AIDevOpsAgentAccessPolicy"
}

# Role the Ops Agent operator web app uses for this Agent Space.
resource "aws_iam_role" "agent_space_operator_app" {
  name        = "${var.agent_space_name}-operator-app"
  description = "Ops Agent operator app role for Agent Space ${var.agent_space_name}"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "aidevops.amazonaws.com" }
        Action    = ["sts:AssumeRole", "sts:TagSession"]
        Condition = {
          StringEquals = { "aws:SourceAccount" = local.account_id }
          ArnLike      = { "aws:SourceArn" = local.agent_space_arns }
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "agent_space_operator_app" {
  role       = aws_iam_role.agent_space_operator_app.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AIDevOpsOperatorAppAccessPolicy"
}

# New IAM roles take a few seconds to become assumable; the Agent Space
# creation validates the roles, so wait before creating it.
resource "time_sleep" "iam_propagation" {
  create_duration = "30s"

  depends_on = [
    aws_iam_role_policy_attachment.agent_space_monitor,
    aws_iam_role_policy_attachment.agent_space_operator_app,
  ]
}

resource "aws_cloudformation_stack" "agent_space" {
  #checkov:skip=CKV_AWS_124:Terraform creates, updates, and deletes this stack and reports its events and failures; no one else operates it, so an SNS topic would have no subscriber.
  name          = var.agent_space_name
  template_body = file("${path.module}/templates/agent-space.yaml")
  on_failure    = "DELETE"

  parameters = {
    AgentSpaceName   = var.agent_space_name
    MonitorRoleArn   = aws_iam_role.agent_space_monitor.arn
    OperatorRoleArn  = aws_iam_role.agent_space_operator_app.arn
    MonitoredAccount = local.account_id
    AutoDeleteDate   = var.auto_delete_date
  }

  depends_on = [time_sleep.iam_propagation]
}
