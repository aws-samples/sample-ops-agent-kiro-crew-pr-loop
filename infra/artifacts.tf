# Private bucket that carries the poller and the Crew fixer to the instance.
# User data downloads both archives at boot with the instance role.
resource "aws_s3_bucket" "artifacts" {
  #checkov:skip=CKV_AWS_18:Holds two deployment archives written only by Terraform; access is audited through CloudTrail and a separate access-log bucket would outlive the demo.
  #checkov:skip=CKV_AWS_144:Deployment archives are rebuilt from the repository on every apply; cross-Region replication adds a second bucket with no recovery value.
  #checkov:skip=CKV2_AWS_62:No consumer for event notifications; the instance reads the objects only at boot.
  bucket_prefix = "closed-loop-agentic-prs-artifacts-"
  force_destroy = true # so one terraform destroy also removes old object versions
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.main.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 7
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
  depends_on = [aws_s3_bucket_versioning.artifacts]
}

resource "aws_s3_bucket_policy" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.artifacts.arn, "${aws_s3_bucket.artifacts.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.artifacts]
}

data "archive_file" "poller" {
  type        = "zip"
  source_dir  = "${path.module}/../poller"
  output_path = "${path.module}/.build/poller.zip"
  excludes    = ["tests", "tests/**", "**/__pycache__/**", ".pytest_cache/**", "**/.DS_Store"]
}

data "archive_file" "crew" {
  type        = "zip"
  source_dir  = "${path.module}/../crew"
  output_path = "${path.module}/.build/crew.zip"
  excludes    = ["**/.DS_Store"]
}

resource "aws_s3_object" "poller" {
  bucket      = aws_s3_bucket.artifacts.id
  key         = "artifacts/poller.zip"
  source      = data.archive_file.poller.output_path
  source_hash = data.archive_file.poller.output_base64sha256
  kms_key_id  = aws_kms_key.main.arn
  depends_on  = [aws_s3_bucket_server_side_encryption_configuration.artifacts]
}

resource "aws_s3_object" "crew" {
  bucket      = aws_s3_bucket.artifacts.id
  key         = "artifacts/crew.zip"
  source      = data.archive_file.crew.output_path
  source_hash = data.archive_file.crew.output_base64sha256
  kms_key_id  = aws_kms_key.main.arn
  depends_on  = [aws_s3_bucket_server_side_encryption_configuration.artifacts]
}
