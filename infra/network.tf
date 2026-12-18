# Dedicated VPC for the Crew host. The instance sits in a private subnet and
# reaches GitHub, Systems Manager, Ops Agent, Kiro, and the Amazon Linux
# package repositories over HTTPS through a NAT gateway. Nothing in the VPC
# accepts inbound connections from the internet.
data "aws_availability_zones" "available" {
  #checkov:skip=CKV_AWS_394:Only the first available zone is used, for one NAT subnet and one instance subnet in a 7-day demo; a new zone changes nothing unless the list order changes, and then Terraform shows the replacement in the plan.
  state = "available"
}

locals {
  name       = "closed-loop-agentic-prs"
  az         = data.aws_availability_zones.available.names[0]
  create_vpc = var.existing_vpc_id == ""
  vpc_id     = local.create_vpc ? aws_vpc.main[0].id : data.aws_vpc.existing[0].id
  igw_id     = local.create_vpc ? aws_internet_gateway.main[0].id : data.aws_internet_gateway.existing[0].id
}

# Optional: an existing VPC (for example when the account's VPC quota is
# used up). Terraform then adds only its own two subnets, route tables, and
# NAT gateway, and changes nothing that already exists in that VPC.
data "aws_vpc" "existing" {
  count = local.create_vpc ? 0 : 1
  id    = var.existing_vpc_id
}

data "aws_internet_gateway" "existing" {
  count = local.create_vpc ? 0 : 1
  filter {
    name   = "attachment.vpc-id"
    values = [var.existing_vpc_id]
  }
}

resource "aws_vpc" "main" {
  count                = local.create_vpc ? 1 : 0
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = local.name }
}

# In a dedicated VPC the default security group allows nothing. An existing
# VPC's default group is left as it is.
resource "aws_default_security_group" "default" {
  count  = local.create_vpc ? 1 : 0
  vpc_id = aws_vpc.main[0].id
  tags   = { Name = "${local.name}-default-deny" }
}

resource "aws_internet_gateway" "main" {
  count  = local.create_vpc ? 1 : 0
  vpc_id = aws_vpc.main[0].id
  tags   = { Name = local.name }
}

# Holds only the NAT gateway. Instances launched here get no public IP.
resource "aws_subnet" "public" {
  vpc_id                  = local.vpc_id
  cidr_block              = var.public_subnet_cidr
  availability_zone       = local.az
  map_public_ip_on_launch = false
  tags                    = { Name = "${local.name}-public-nat" }
}

resource "aws_subnet" "private" {
  vpc_id                  = local.vpc_id
  cidr_block              = var.private_subnet_cidr
  availability_zone       = local.az
  map_public_ip_on_launch = false
  tags                    = { Name = "${local.name}-private" }
}

resource "aws_eip" "nat" {
  domain = "vpc"
  tags   = { Name = "${local.name}-nat" }
}

resource "aws_nat_gateway" "main" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.public.id
  tags          = { Name = local.name }
  depends_on    = [aws_internet_gateway.main]
}

resource "aws_route_table" "public" {
  vpc_id = local.vpc_id
  tags   = { Name = "${local.name}-public" }
}

resource "aws_route" "public_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = local.igw_id
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table" "private" {
  vpc_id = local.vpc_id
  tags   = { Name = "${local.name}-private" }
}

resource "aws_route" "private_nat" {
  route_table_id         = aws_route_table.private.id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.main.id
}

resource "aws_route_table_association" "private" {
  subnet_id      = aws_subnet.private.id
  route_table_id = aws_route_table.private.id
}

# Instance security group: no ingress rules at all. Egress is HTTPS only;
# security groups do not filter traffic to the VPC DNS resolver or the
# instance metadata and time services, so no other rule is needed.
resource "aws_security_group" "crew" {
  name_prefix = "${local.name}-crew-"
  description = "Crew host: no inbound, HTTPS outbound only"
  vpc_id      = local.vpc_id
  tags        = { Name = "${local.name}-crew" }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "crew_https" {
  #checkov:skip=CKV_AWS_382:Egress must reach GitHub, Systems Manager, Ops Agent, Kiro, and package repositories, whose addresses are not fixed; it is limited to TCP 443 and there are no inbound rules.
  security_group_id = aws_security_group.crew.id
  description       = "HTTPS to GitHub, AWS APIs, Kiro, and package repositories"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

# Flow logs, encrypted with the demo key: for the whole VPC when Terraform
# creates it, otherwise for the two subnets it adds.
resource "aws_flow_log" "main" {
  count                = local.create_vpc ? 1 : 0
  vpc_id               = aws_vpc.main[0].id
  traffic_type         = "ALL"
  log_destination_type = "cloud-watch-logs"
  log_destination      = aws_cloudwatch_log_group.flow_logs.arn
  iam_role_arn         = aws_iam_role.flow_logs.arn
  tags                 = { Name = local.name }
}

resource "aws_flow_log" "subnets" {
  for_each             = local.create_vpc ? {} : { public = aws_subnet.public.id, private = aws_subnet.private.id }
  subnet_id            = each.value
  traffic_type         = "ALL"
  log_destination_type = "cloud-watch-logs"
  log_destination      = aws_cloudwatch_log_group.flow_logs.arn
  iam_role_arn         = aws_iam_role.flow_logs.arn
  tags                 = { Name = "${local.name}-${each.key}" }
}

resource "aws_iam_role" "flow_logs" {
  name = "${local.name}-flow-logs"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "vpc-flow-logs.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = local.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:${local.partition}:ec2:${var.region}:${local.account_id}:vpc-flow-log/*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "flow_logs" {
  name = "write-flow-logs"
  role = aws_iam_role.flow_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogGroups", "logs:DescribeLogStreams"]
      Resource = ["${aws_cloudwatch_log_group.flow_logs.arn}", "${aws_cloudwatch_log_group.flow_logs.arn}:*"]
    }]
  })
}
