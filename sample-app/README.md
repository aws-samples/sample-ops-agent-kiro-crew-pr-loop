# AnyCompany CRM sample application

A small CRM backend used to demonstrate automated code change risk reviews on pull requests. It contains the REST API Lambda handlers, the database schema and seed data, two event-processing Lambda functions, and the IAM role for the API Lambda.

## Layout

```text
backend/
  rest-api/proxy/          # API Gateway Lambda proxy: CRUD endpoints for the CRM
    handlers/              # accounts, opportunities, team-members, industries
    index.py               # Lambda entry point
    router.py              # request parsing and routing
    db_connection.py       # PostgreSQL connection pool (credentials from Secrets Manager)
    cors_handler.py        # CORS headers
    error_handler.py       # error response formatting
    s3_integration.py      # pre-signed image URLs
    validation.py          # request validation
  database/seed-function/  # creates the schema and loads seed data
  queue-consumer/          # SQS consumer Lambda (TypeScript)
  target-lambda/           # CRM event processor Lambda (TypeScript)
infra/
  lambda-iam.tf            # least-privilege execution role for the proxy Lambda
  variables.tf
tests/                     # pytest suite for the dependency-free proxy modules
```

## Build and test

You need Python 3.9 or later and [uv](https://docs.astral.sh/uv/).

```bash
make test
```

The target byte-compiles every Python module under `backend/` and runs the unit tests in `tests/` for `validation.py`, `router.py`, and `error_handler.py`. The TypeScript functions are source only; they are not built here.

## Configuration

The proxy Lambda reads these environment variables:

| Variable | Purpose |
| --- | --- |
| `DATABASE_SECRET_ARN` | Secrets Manager secret with `username`, `password`, `host`, `port`, `dbname` |
| `DATABASE_PROXY_ENDPOINT`, `DATABASE_NAME` | Optional overrides for the database host and name |
| `CRM_IMAGES_BUCKET` | S3 bucket with account and team member images |
| `ALLOWED_ORIGINS` | JSON list of allowed CORS origins |

See [AGENTS.md](AGENTS.md) for how the components depend on each other.
