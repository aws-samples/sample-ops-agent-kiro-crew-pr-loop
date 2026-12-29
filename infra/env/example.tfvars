# Values for one deployment in its own Terraform workspace. Copy to
# env/<name>.tfvars (gitignored) and use it with the matching workspace:
#   terraform -chdir=infra workspace new acct-<name>
#   TF_WORKSPACE=acct-<name> terraform -chdir=infra plan -var-file=env/<name>.tfvars
# Set every variable that infra/terraform.tfvars sets, so the auto-loaded file
# cannot leak values from another deployment.
# region            = "us-east-1"   # Agent Space and Crew host Region; must offer AWS Ops Agent
aws_profile         = "default"
expected_account_id = "111122223333"
auto_delete_date    = "2026-12-30"
github_repo         = "OWNER/closed-loop-crm-demo"
existing_vpc_id     = ""
public_subnet_cidr  = "10.42.0.0/24"
private_subnet_cidr = "10.42.1.0/24"
crew_login          = "APP-SLUG[bot]"
crew_git_name       = "APP-SLUG[bot]"
crew_git_email      = "BOT-USER-ID+APP-SLUG[bot]@users.noreply.github.com"
ops_agent_bot_login = ""
