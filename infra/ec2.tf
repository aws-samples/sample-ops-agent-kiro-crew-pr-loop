# The Crew host: Amazon Linux 2023 in the private subnet, no public IP, no
# inbound rules, IMDSv2 only, encrypted root volume. Access is through
# Session Manager only. User data holds no secrets.
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_instance" "crew" {
  ami                         = data.aws_ssm_parameter.al2023.insecure_value
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.private.id
  vpc_security_group_ids      = [aws_security_group.crew.id]
  associate_public_ip_address = false
  iam_instance_profile        = aws_iam_instance_profile.crew.name
  monitoring                  = true
  ebs_optimized               = true
  user_data_replace_on_change = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "disabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 30
    encrypted             = true
    kms_key_id            = aws_kms_key.main.arn
    delete_on_termination = true
  }

  user_data = templatefile("${path.module}/templates/user-data.sh.tftpl", {
    region                 = var.region
    bucket                 = aws_s3_bucket.artifacts.id
    poller_key             = aws_s3_object.poller.key
    crew_key               = aws_s3_object.crew.key
    artifacts_hash         = sha256("${data.archive_file.poller.output_base64sha256}${data.archive_file.crew.output_base64sha256}")
    github_repo            = var.github_repo
    ops_agent_bot_login    = var.ops_agent_bot_login
    crew_login             = var.crew_login
    crew_git_name          = var.crew_git_name
    crew_git_email         = var.crew_git_email
    agent_space_id         = aws_cloudformation_stack.agent_space.outputs["AgentSpaceId"]
    github_token_secret_id = aws_secretsmanager_secret.github_token.arn
    github_app_secret_id   = aws_secretsmanager_secret.github_app.arn
    kiro_api_key_secret_id = aws_secretsmanager_secret.kiro_api_key.arn
    poller_log_group       = aws_cloudwatch_log_group.poller.name
    fixer_log_group        = aws_cloudwatch_log_group.fixer.name
    agent_role_arn         = aws_iam_role.crew_agent.arn
  })

  tags        = { Name = "${local.name}-crew" }
  volume_tags = { Name = "${local.name}-crew", project = "closed-loop-agentic-prs", auto-delete = var.auto_delete_date }

  depends_on = [
    aws_route.private_nat,
    aws_route_table_association.private,
    aws_iam_role_policy.crew_instance,
    aws_iam_role_policy.crew_agent,
    aws_iam_role_policy_attachment.crew_ssm,
  ]
}
