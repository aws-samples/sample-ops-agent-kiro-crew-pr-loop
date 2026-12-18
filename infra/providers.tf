provider "aws" {
  region  = var.region
  profile = var.aws_profile

  # Every resource carries these tags so it can be found, and so account
  # cleanup automation that removes untagged resources leaves it alone until
  # the auto-delete date.
  default_tags {
    tags = {
      project     = "closed-loop-agentic-prs"
      auto-delete = var.auto_delete_date
    }
  }
}
