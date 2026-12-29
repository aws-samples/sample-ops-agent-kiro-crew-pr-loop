output "agent_space_id" {
  description = "ID of the demo Agent Space."
  value       = aws_cloudformation_stack.agent_space.outputs["AgentSpaceId"]
}

output "agent_space_arn" {
  description = "ARN of the demo Agent Space."
  value       = aws_cloudformation_stack.agent_space.outputs["AgentSpaceArn"]
}

output "destroy_command" {
  description = "Command that removes everything this Terraform root created."
  value       = terraform.workspace == "default" ? "cd infra && terraform destroy -var auto_delete_date=${var.auto_delete_date}" : "TF_WORKSPACE=${terraform.workspace} terraform -chdir=infra destroy -var-file=env/${trimprefix(terraform.workspace, "acct-")}.tfvars"
}
output "instance_id" {
  description = "ID of the Crew EC2 instance."
  value       = aws_instance.crew.id
}
output "security_group_id" {
  description = "Security group of the Crew instance (no inbound rules)."
  value       = aws_security_group.crew.id
}
output "github_token_secret_arn" {
  description = "Secrets Manager secret for the Crew GitHub credential (created empty)."
  value       = aws_secretsmanager_secret.github_token.arn
}
output "github_app_secret_arn" {
  description = "Secrets Manager secret for the Crew GitHub App credential (created empty)."
  value       = aws_secretsmanager_secret.github_app.arn
}

output "region" {
  description = "AWS Region this workspace deploys to (the Agent Space and the Crew host)."
  value       = var.region
}

output "account_id" {
  description = "AWS account this workspace deploys to."
  value       = local.account_id
}

output "kiro_api_key_secret_arn" {
  description = "Secrets Manager secret for the Kiro API key (created empty)."
  value       = aws_secretsmanager_secret.kiro_api_key.arn
}
output "poller_log_group" {
  description = "CloudWatch Logs group for the poller."
  value       = aws_cloudwatch_log_group.poller.name
}
output "fixer_log_group" {
  description = "CloudWatch Logs group for the fixer."
  value       = aws_cloudwatch_log_group.fixer.name
}
output "artifact_bucket" {
  description = "Private S3 bucket holding the poller and crew archives."
  value       = aws_s3_bucket.artifacts.id
}
output "ssm_start_session_command" {
  description = "Open a shell on the instance through Session Manager."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.crew.id}"
}
