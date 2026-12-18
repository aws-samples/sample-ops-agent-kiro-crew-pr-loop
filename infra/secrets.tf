# Three empty secrets. Terraform never creates a secret version, so the values
# never enter Terraform state or plan output. Store the values yourself with
# `aws secretsmanager put-secret-value` (see README.md, Deploy step 4).
resource "aws_secretsmanager_secret" "github_token" {
  #checkov:skip=CKV2_AWS_57:The value is a fine-grained personal access token or GitHub App key issued by GitHub; Secrets Manager cannot rotate it without a custom rotation function. The token itself expires, and the secret is deleted with the demo.
  name_prefix             = "closed-loop-agentic-prs/github-token-"
  description             = "Crew GitHub credential for the private demo repository (Contents and Pull requests read/write, Metadata read). Value set by hand."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "github_app" {
  #checkov:skip=CKV2_AWS_57:The value is a GitHub App private key generated in GitHub; Secrets Manager cannot rotate it without a custom rotation function. Rotate it in the App settings; the secret is deleted with the demo.
  name_prefix             = "closed-loop-agentic-prs/github-app-"
  description             = "Crew GitHub App credential, JSON with app_id, installation_id and private_key. The poller mints repo-scoped installation tokens from it. Value set by hand."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "kiro_api_key" {
  #checkov:skip=CKV2_AWS_57:The value is a Kiro API key created in the Kiro web app; Secrets Manager cannot rotate it. The secret is deleted with the demo.
  name_prefix             = "closed-loop-agentic-prs/kiro-api-key-"
  description             = "Kiro API key for headless kiro-cli on the Crew host. Value set by hand."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}
