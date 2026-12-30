# Self-fixing pull requests with AWS Ops Agent and Kiro Crew

A Kiro Crew agent on Amazon EC2 fixes its own blocked pull requests by using AWS Ops Agent (formerly AWS DevOps Agent) Code Change Risk Analysis. A human approves and merges at the end.

## Architecture

![Architecture diagram of the self-fixing pull request loop between a private GitHub repository, AWS Ops Agent, and a Kiro Crew host on Amazon EC2 in a private subnet.](blog/figures/figure-1-architecture.png)

1. A pull request labeled `crew` opens on the private demo repository. `scripts/demo.sh` mints a Crew GitHub App installation token and opens it from a seeded `risky/*` branch as the App, so the App is the author and you can approve.
2. AWS Ops Agent Code Change Risk Analysis reviews the pull request automatically through the AWS DevOps Agent GitHub App, posts comments, and sets the commit status `aws-devops-agent/code-change-risk-analysis`. Automatic reviews run only on private repositories connected through the App.
3. A poller on the instance checks GitHub every 5 minutes from a systemd timer, with installation tokens minted per poll and scoped to the demo repository. When the status fails (BLOCK), it passes findings written by the verified Ops Agent bot, and no one else, to `crew/fix-pr.sh`.
4. `fix-pr.sh` runs the Kiro CLI agent and the tests as a separate `crewagent` user that can't reach instance metadata, the GitHub token, or the App key. It checks the agent's patch and pushes one fix commit as the App. After 3 rounds it labels the pull request `needs-human` and stops.
5. Branch protection on `main` should require the status check and one human approval, with `enforce_admins` so no one bypasses it. The status check alone isn't enough: it passes on Deploy with Caution and when a review times out or fails. The human approval is the gate.

All outbound traffic from the host leaves through the NAT gateway and the internet gateway. `blog/architecture.py` renders the diagram, and `blog/architecture.mmd` is a Mermaid version.

## Repository layout

| Path | Contents |
| --- | --- |
| `infra/` | One Terraform root: Agent Space (CloudFormation stack), VPC with private subnet and NAT gateway, KMS key, three empty Secrets Manager secrets (GitHub App, Kiro API key, token fallback), CloudWatch Logs groups, private S3 artifact bucket, instance role, agent role, and the EC2 Crew host. `env/example.tfvars` is the per-deployment var file template |
| `crew/` | kiro-cli custom agent `closed-loop-fixer`, its steering file, `fix-pr.sh` (clone, check, commit, push), `run-agent.sh` (agent and tests, as the agent user), `power-setup.sh` |
| `poller/` | Pull request poller (Python 3.9 standard library plus boto3 and cryptography for GitHub App JWTs) with unit tests |
| `github/` | Private repository bootstrap from `sample-app/`, `seed-branch.sh` for fresh risky branches, labels, branch protection |
| `sample-app/` | CRM sample backend with tests and three seeded risky changes as patches |
| `scripts/` | `demo.sh`, `request-review.py` (Ops Agent chat review), and tests for the fixer |

## Prerequisites

- An AWS account and Region where AWS Ops Agent is available, such as US East (N. Virginia) or US West (Oregon) (see [Deploy in another Region](#deploy-in-another-region)), and a role that can create IAM roles, VPC resources, EC2 instances, KMS keys, Secrets Manager secrets, S3 buckets, and CloudFormation stacks, plus `aidevops:InitiateServiceRegistration` for the GitHub connection.
- Terraform 1.6 or later, the AWS CLI, Python 3.9 or later, [uv](https://docs.astral.sh/uv/), and the GitHub CLI (`gh auth login`).
- A GitHub account whose plan supports branch protection on private repositories (GitHub Pro, Team, or Enterprise).
- A GitHub App for Crew installed only on the demo repository ("Only select repositories"), with Contents and Pull requests read and write, Commit statuses read, and Metadata read, and its private key. The App opens the demo pull request and pushes the fixes, so your own GitHub login can approve.
- A Kiro subscription that can create API keys (Pro, Pro+, Pro Max, or Power) for headless kiro-cli.

## Deploy

Each deployment uses its own Terraform workspace and var file, so it never touches another deployment's state. The examples use the workspace `demo` and `infra/env/demo.tfvars` (gitignored).

1. Create the private demo repository and labels, and protect `main`:

   ```bash
   github/bootstrap-private-repo.sh OWNER closed-loop-crm-demo
   github/labels.sh OWNER/closed-loop-crm-demo
   github/branch-protection.sh OWNER/closed-loop-crm-demo
   ```

2. Copy `infra/env/example.tfvars` to `infra/env/demo.tfvars` and set `expected_account_id`, `aws_profile`, `auto_delete_date`, `github_repo`, optionally `region` (default `us-east-1`), and the App's `crew_login`, `crew_git_name`, and `crew_git_email`. Then deploy:

   ```bash
   terraform -chdir=infra init
   terraform -chdir=infra workspace new demo
   TF_WORKSPACE=demo terraform -chdir=infra apply -var-file=env/demo.tfvars
   ```

   A postcondition stops the plan if your credentials point at a different account than `expected_account_id`.

3. Connect the repository to the new Agent Space. Registration is a browser flow that must finish within 10 minutes:
   1. In the AWS Ops Agent console, open the new Agent Space.
   2. Choose **Capability Providers**, **Registration**, and then **GitHub**.
   3. Install the **AWS DevOps Agent GitHub App** on your account with **Read and write**, and select only the demo repository.
   4. Under **Pipeline**, add the repository. **Auto trigger change review** is on by default.
   5. Under **Advanced settings**, add a trigger filter group with the target branch pattern `^main$`.
   6. Wait one to two hours for the first indexing.

4. Store the App secret (one JSON value with `app_id`, `installation_id`, and `private_key`) and the Kiro API key. Terraform creates the secrets empty and never writes their values:

   ```bash
   umask 077
   tmp="$(mktemp -d)"
   python3 - "$tmp/app.json" <<'EOF'
   import json, sys
   key = open("crew-app-key.pem").read()
   json.dump({"app_id": "APP_ID", "installation_id": "INSTALLATION_ID", "private_key": key}, open(sys.argv[1], "w"))
   EOF
   aws secretsmanager put-secret-value \
     --secret-id "$(TF_WORKSPACE=demo terraform -chdir=infra output -raw github_app_secret_arn)" \
     --secret-string "file://$tmp/app.json"
   rm -rf "$tmp"
   ```

   Store the Kiro API key the same way into `kiro_api_key_secret_arn`, then delete the key files.

5. Open a calibration pull request and read the Ops Agent bot login (`scripts/demo.sh --calibrate`, below). Set `ops_agent_bot_login` in the var file and apply again. Until it is set, the poller trusts no finding and hands every blocked pull request to a human. In our run in us-east-1 the login was `aws-devops-agent-us-east-1[bot]`. The login can differ by Region, so read it again after you deploy in another Region.

### Deploy in another Region

The deployment Region is one Terraform variable, `region` (default `us-east-1`). Set it in your var file, for example:

```hcl
region = "us-west-2"
```

Terraform creates every resource in that Region: the Agent Space, VPC, KMS key, secrets, log groups, artifact bucket, and the Crew host. Then `crew/power-setup.sh`, run by user data, points the fixer agent's Ops Agent MCP endpoint (`https://connect.aidevops.REGION.api.aws/mcp`) and its SigV4 Region at the same Region. The committed `crew/agents/closed-loop-fixer.json` keeps `us-east-1` as its default, so you never edit it by hand.

- Choose a Region where AWS Ops Agent is available. Terraform checks only that `region` looks like a Region code. An unsupported Region fails when the Agent Space stack is created.
- Use one workspace and one var file per Region. Do not change `region` in an existing workspace: Terraform would replace every resource, including the Agent Space and its GitHub registration.
- After the first apply in a new Region, register the repository with the new Agent Space (step 3) and read `ops_agent_bot_login` again (step 5).
- `scripts/demo.sh` reads the Region from `terraform output region`. For your own `aws` commands, pass `--region` or export `AWS_REGION`, for example `export AWS_REGION="$(TF_WORKSPACE=demo terraform -chdir=infra output -raw region)"`.

## Run the demo

```bash
github/seed-branch.sh OWNER/closed-loop-crm-demo sample-app/patches/01-wildcard-iam.patch risky/wildcard-iam-1
TF_WORKSPACE=demo scripts/demo.sh --calibrate --repo OWNER/closed-loop-crm-demo --branch risky/wildcard-iam-1
TF_WORKSPACE=demo scripts/demo.sh --repo OWNER/closed-loop-crm-demo --branch risky/wildcard-iam-1
```

`--calibrate` opens the pull request as the App without the `crew` label, waits for the review status, and prints the login and type of every comment author. The run without `--calibrate` adds the `crew` label as the App, starts `closed-loop-poller.service` on the instance with `aws ssm send-command`, and prints the poller's CloudWatch Logs. It stops before writing anything if a secret is empty or the account does not match. Add `--dry-run` to change nothing and run the poller locally with `DRY_RUN=1`.

When the status passes, read the findings and the fix commit, then approve and merge as yourself in the GitHub UI. Crew never approves or merges.

### Run the demo again

The commands above work once per branch name. `seed-branch.sh` refuses a branch that already exists, and once the pull request is merged the branch has no changes left. A later `demo.sh` run then fails with `gh: Validation Failed (HTTP 422)`. The same error appears when the branch does not exist at all, for example when the seed step did not push it.

To run the demo again, reset the demo repository, seed the branch again, and run the demo without `--calibrate`:

```bash
github/reset-demo.sh OWNER/closed-loop-crm-demo --dry-run          # optional: show what would change
github/reset-demo.sh OWNER/closed-loop-crm-demo --close-open-prs
github/seed-branch.sh OWNER/closed-loop-crm-demo sample-app/patches/01-wildcard-iam.patch risky/wildcard-iam-1
TF_WORKSPACE=demo scripts/demo.sh --repo OWNER/closed-loop-crm-demo --branch risky/wildcard-iam-1
```

- `reset-demo.sh` deletes only finished `risky/*` branches: no pull request from the branch is open, and it is either merged into `main` or its head is the head of a closed pull request. It keeps branches that never had a pull request. It keeps and reports a branch with an open pull request, or with commits that no pull request covered, and exits with code 2. `--close-open-prs` first closes pull requests that a previous run left open, for example after `--calibrate`. Without it, those branches are kept.
- `seed-branch.sh` must print `Pushed risky/wildcard-iam-1`. It runs as your `gh` login, which must be able to see the private repository. Otherwise the script stops with `visibility ''` and `demo.sh` fails with HTTP 422.
- `--calibrate` is needed once per Agent Space, to find `ops_agent_bot_login`. Run it again only after you deploy a new Agent Space, for example in another account or Region.
- To skip the seed step, use a default branch instead: `demo.sh` re-creates `risky/wildcard-iam`, `risky/remove-db-timeout`, and `risky/rename-account-name` from `main` when they are missing, so `--branch risky/wildcard-iam` works right after a reset.

Open a shell on the instance, or forward the loopback Kiro Crew dashboard, through Session Manager:

```bash
aws ssm start-session --target "$(TF_WORKSPACE=demo terraform -chdir=infra output -raw instance_id)"
aws ssm start-session --target "$(TF_WORKSPACE=demo terraform -chdir=infra output -raw instance_id)" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["5476"],"localPortNumber":["5476"]}'
```

## Security

- The instance has no public IP and its security group has no inbound rules; egress is TCP 443 only. sshd is disabled, and access is through Session Manager only.
- IMDSv2 is required with a hop limit of 1. The root volume, secrets, log groups, and artifact bucket are encrypted with one customer managed KMS key with rotation.
- The instance role names its resources in every statement and uses no wildcard actions: Systems Manager core, `GetSecretValue` on the Crew secrets, `kms:Decrypt` only through Secrets Manager and S3, log writes on two log groups, `s3:GetObject` on the artifacts, and `sts:AssumeRole` on the agent role. The agent role allows only the Ops Agent chat and review actions on the demo Agent Space.
- Secret values live only in Secrets Manager: not in Terraform state, user data, code, or logs. Poller logs are JSON lines with token redaction.
- The poller accepts findings only from the configured Ops Agent bot login with GitHub user type `Bot`, because pull request comments are a prompt-injection path. That filter doesn't stop an instruction relayed through the bot's findings or the pull request code, so the agent runs isolated:
  - `run-agent.sh` runs the agent and `make test` as `crewagent` through one sudo rule. nftables rules block that user from instance metadata (`169.254.169.254` and `fd00:ec2::254`) and from the Kiro Crew Gateway port. The script refuses to run if metadata is reachable.
  - `crewagent` never receives the GitHub token or the App key. For each run the poller assumes the agent role and passes only those session credentials (up to one hour).
  - The kiro-cli binary, agent definition, steering, and Kiro Power are root-owned, and each run starts from a fresh home directory copied from a root-owned template.
  - The agent returns a patch. `fix-pr.sh` refuses it if it touches `.github/` or `.kiro/` or adds a symlink, then commits with hooks off and pushes with a Contents-only token.
  - The agent can still read the Kiro API key it signs in with, use the agent role for up to an hour, and reach the internet through the NAT gateway. Connect only repositories you trust.
  - See `crew/README.md` for details.
- The Crew credential could merge with Contents write; branch protection with `enforce_admins` and a required human approval is what prevents it. Without branch protection, a passing status does not stop a merge without an approval.
- In this demo the Agent Space monitors the same account that runs the agent's compute. For production, keep agent compute out of the monitored accounts.
- See also [SECURITY.md](SECURITY.md).

## Cost

Code Change Risk Analysis is generally available and is available at no additional cost through February 2, 2027; after that, static analysis and verification testing are billed per agent-second ([AWS Ops Agent pricing](https://aws.amazon.com/devops-agent/pricing/)). Each fix round adds two reviews (the fixer's inner-loop check and the re-review), so a pull request that uses all three rounds runs up to seven reviews.

The infrastructure costs about $71 per month in US East (N. Virginia) before data and logs: EC2 `t3.medium` ($0.0416 per hour), one NAT gateway ($0.045 per hour plus $0.045 per GB) with one public IPv4 address ($0.005 per hour), 30 GiB of gp3 ($0.08 per GB-month), 3 secrets ($0.40 each per month), and one KMS key ($1 per month). Run the destroy command below when you finish.

## Cleanup

One command removes every AWS resource this sample creates in the workspace, including the Agent Space:

```bash
TF_WORKSPACE=demo terraform -chdir=infra destroy -var-file=env/demo.tfvars
```

The secrets and the KMS key enter a 7-day deletion window. Delete the private GitHub repository yourself if you no longer need it (`gh repo delete OWNER/closed-loop-crm-demo`), uninstall the AWS DevOps Agent GitHub App and the Crew App from it, delete the Crew App's private key, and revoke the Kiro API key.

## Security issue notifications

See [CONTRIBUTING](CONTRIBUTING.md#security-issue-notifications) for more information.

## License

This library is licensed under the MIT-0 License. See the [LICENSE](LICENSE) file.
