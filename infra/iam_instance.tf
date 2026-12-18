# Instance role for the Crew host. Every statement names its resources; no
# statement uses a wildcard action.
resource "aws_iam_role" "crew_instance" {
  name        = "${local.name}-crew-instance"
  description = "Crew host on EC2: Systems Manager, its two secrets, its log groups, its artifacts, and the demo Agent Space"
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
        # Ops Agent calls the fixer makes through the SigV4 MCP server. Chat
        # actions are documented (FACT_SHEET F-29). A review request through
        # create_code_change_risk_analysis is recorded in CloudTrail as
        # aidevops:CreateBacklogTask (F-77); the task reads match the names in
        # the AIDevOpsOperatorAppAccessPolicy managed policy.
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
      },
    ]
  })
}

resource "aws_iam_instance_profile" "crew" {
  name = "${local.name}-crew-instance"
  role = aws_iam_role.crew_instance.name
}
