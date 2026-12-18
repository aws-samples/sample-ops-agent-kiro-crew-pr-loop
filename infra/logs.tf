# Structured (JSON-lines) logs from the poller and the fixer, shipped by the
# CloudWatch agent on the instance, plus VPC flow logs. Retained for one year
# (CKV_AWS_338); terraform destroy deletes the log groups with the demo.
resource "aws_cloudwatch_log_group" "poller" {
  name              = "/closed-loop-agentic-prs/poller"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_cloudwatch_log_group" "fixer" {
  name              = "/closed-loop-agentic-prs/fixer"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_cloudwatch_log_group" "flow_logs" {
  name              = "/closed-loop-agentic-prs/vpc-flow-logs"
  retention_in_days = 365
  kms_key_id        = aws_kms_key.main.arn
}
