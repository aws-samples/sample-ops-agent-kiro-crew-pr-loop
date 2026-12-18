# Security

## Reporting a vulnerability

If you discover a potential security issue in this project, we ask that you notify AWS/Amazon Security through our [vulnerability reporting page](https://aws.amazon.com/security/vulnerability-reporting/). Please do **not** create a public GitHub issue.

## Security model of this sample

This sample is a demonstration, not a production system. Its design choices are documented in [README.md](README.md#security) and [crew/README.md](crew/README.md). In short:

- The Kiro Crew EC2 instance has no inbound security group rules, requires IMDSv2, uses AWS Systems Manager Session Manager for access, and uses an encrypted EBS volume.
- Credentials (the Crew GitHub credential and the Kiro API key) are stored only in AWS Secrets Manager. They are never written to code, user data, logs, or Terraform state.
- The Crew GitHub identity can push branches and open pull requests. Branch protection on `main` (required status check, one human approval, no admin bypass) is what prevents it from merging.
- The poller acts only on comments written by the verified Ops Agent bot identity, because pull request comments are a prompt-injection path.
