variable "function_name" {
  description = "Name of the CRM REST API proxy Lambda function."
  type        = string
  default     = "crm-rest-api-proxy"
}

variable "database_secret_arn" {
  description = "ARN of the Secrets Manager secret that holds the database credentials (DATABASE_SECRET_ARN)."
  type        = string
}

variable "images_bucket_arn" {
  description = "ARN of the S3 bucket that holds account and team member images (CRM_IMAGES_BUCKET)."
  type        = string
}
