variable "region" {
  description = "AWS Region for every resource, including the Agent Space. The Crew host's fixer agent calls the Ops Agent endpoint in this same Region. Must be a Region where AWS Ops Agent is available."
  type        = string
  default     = "us-east-1"

  validation {
    condition     = can(regex("^[a-z]{2}(-[a-z]+)+-[0-9]+$", var.region))
    error_message = "region must be an AWS Region code, for example us-east-1 or us-west-2."
  }
}

variable "aws_profile" {
  description = "AWS CLI profile for the account that hosts the demo (the Agent Space monitors only this account)."
  type        = string
  default     = "second-account"
}

variable "auto_delete_date" {
  description = "Value of the auto-delete tag, in YYYY-MM-DD format (for example, 7 days after deployment)."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}$", var.auto_delete_date))
    error_message = "auto_delete_date must use the format YYYY-MM-DD."
  }
}

variable "agent_space_name" {
  description = "Name of the demo Agent Space."
  type        = string
  default     = "closed-loop-agentic-prs"
}
variable "github_repo" {
  description = "Private GitHub repository the poller watches, as OWNER/REPO (for example the copy that github/bootstrap-private-repo.sh creates). Empty leaves the poller unconfigured."
  type        = string
  default     = ""
  validation {
    condition     = var.github_repo == "" || can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repo))
    error_message = "github_repo must be empty or OWNER/REPO."
  }
}
variable "ops_agent_bot_login" {
  description = "GitHub login that posts Ops Agent review comments. Not documented; set it to the login seen on the first review. Empty means no finding is trusted and blocked pull requests go to a human."
  type        = string
  default     = ""
}
variable "crew_login" {
  description = "GitHub login of the Crew credential (it writes the round marker comments). Empty makes the poller look it up with GET /user, which works for a personal access token but not for a GitHub App."
  type        = string
  default     = ""
}
variable "expected_account_id" {
  description = "AWS account ID this deployment must run in. A plan or apply against any other account fails. Empty skips the check."
  type        = string
  default     = ""

  validation {
    condition     = var.expected_account_id == "" || can(regex("^[0-9]{12}$", var.expected_account_id))
    error_message = "expected_account_id must be empty or a 12-digit AWS account ID."
  }
}

variable "crew_git_name" {
  description = "Commit author name for Crew fix commits, for example the GitHub App bot user SLUG[bot]. Empty keeps the fixer default."
  type        = string
  default     = ""
}

variable "crew_git_email" {
  description = "Commit author email for Crew fix commits, for example ID+SLUG[bot]@users.noreply.github.com. Empty keeps the fixer default."
  type        = string
  default     = ""
}

variable "vpc_cidr" {
  description = "CIDR block of the dedicated VPC for the Crew host."
  type        = string
  default     = "10.42.0.0/16"
}
variable "instance_type" {
  description = "EC2 instance type for the Crew host."
  type        = string
  default     = "t3.medium"
}
variable "existing_vpc_id" {
  description = "Optional ID of an existing VPC with an internet gateway. Empty creates a dedicated VPC from vpc_cidr. When set, Terraform adds only its own subnets, route tables, and NAT gateway to that VPC."
  type        = string
  default     = ""
}
variable "public_subnet_cidr" {
  description = "CIDR of the subnet that holds only the NAT gateway. Must be inside the VPC and unused."
  type        = string
  default     = "10.42.0.0/24"
}
variable "private_subnet_cidr" {
  description = "CIDR of the private subnet for the Crew instance. Must be inside the VPC and unused."
  type        = string
  default     = "10.42.1.0/24"
}
