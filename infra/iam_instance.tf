# Instance role for the Crew host. Every statement names its resources; no
# statement uses a wildcard action.
resource "aws_iam_role" "crew_instance" {
  name        = "${local.name}-crew-instance"
  description = "Crew host on EC2: Systems Manager, its secrets, its log groups, its artifacts, and the agent role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = local.account_id } }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "crew_ssm" {
  role       = aws_iam_role.crew_instance.name
  policy_arn = "arn:${local.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "crew_instance" {
  name = "closed-loop-crew"
  role = aws_iam_role.crew_instance.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadCrewSecrets"
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"]
        Resource = [aws_secretsmanager_secret.github_token.arn, aws_secretsmanager_secret.github_app.arn, aws_secretsmanager_secret.kiro_api_key.arn]
      },
      {
        Sid      = "DecryptThroughSecretsManagerAndS3"
        Effect   = "Allow"
        Action   = ["kms:Decrypt"]
        Resource = [aws_kms_key.main.arn]
        Condition = {
          StringEquals = {
            "kms:ViaService" = ["secretsmanager.${var.region}.amazonaws.com", "s3.${var.region}.amazonaws.com"]
          }
        }
      },
      {
        Sid    = "WriteDemoLogs"
        Effect = "Allow"
        Action = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
        Resource = [
          aws_cloudwatch_log_group.poller.arn, "${aws_cloudwatch_log_group.poller.arn}:*",
          aws_cloudwatch_log_group.fixer.arn, "${aws_cloudwatch_log_group.fixer.arn}:*",
        ]
      },
      {
        Sid      = "ReadArtifacts"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["${aws_s3_bucket.artifacts.arn}/artifacts/*"]
      },
      {
        # The poller hands the fixer agent short-lived credentials from the
        # agent role; the agent user itself cannot reach instance metadata.
        Sid      = "AssumeAgentRole"
        Effect   = "Allow"
        Action   = ["sts:AssumeRole"]
        Resource = [aws_iam_role.crew_agent.arn]
      },
    ]
  })
}

resource "aws_iam_instance_profile" "crew" {
  name = "${local.name}-crew-instance"
  role = aws_iam_role.crew_instance.name
}

# Role for the fixer agent. The agent runs as the crewagent OS user, which the
# host firewall keeps away from instance metadata, so it never holds the
# instance role (and cannot read the GitHub App key). The poller assumes this
# role for each fixer run and passes the session credentials to the agent.
resource "aws_iam_role" "crew_agent" {
  name                 = "${local.name}-crew-agent"
  description          = "Fixer agent on the Crew host: the demo Agent Space only"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = aws_iam_role.crew_instance.arn }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "crew_agent" {
  name = "closed-loop-crew-agent"
  role = aws_iam_role.crew_agent.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      # Ops Agent calls the fixer makes through the SigV4 MCP server. A review
      # request through create_code_change_risk_analysis is recorded in
      # CloudTrail as aidevops:CreateBacklogTask; the task reads match the
      # names in the AIDevOpsOperatorAppAccessPolicy managed policy.
      Sid    = "UseDemoAgentSpace"
      Effect = "Allow"
      Action = [
        "aidevops:GetAgentSpace",
        "aidevops:CreateChat",
        "aidevops:SendMessage",
        "aidevops:GetChat",
        "aidevops:ListChats",
        "aidevops:CreateBacklogTask",
        "aidevops:GetBacklogTask",
        "aidevops:ListJournalRecords",
        "aidevops:ListExecutions",
      ]
      Resource = [
        aws_cloudformation_stack.agent_space.outputs["AgentSpaceArn"],
        "${aws_cloudformation_stack.agent_space.outputs["AgentSpaceArn"]}/*",
      ]
    }]
  })
}
