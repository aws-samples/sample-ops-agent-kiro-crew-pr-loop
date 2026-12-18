# Component map for agents

Use this map to judge the impact of a change. Each entry names what a component reads or writes and who depends on it.

## REST API proxy Lambda (`backend/rest-api/proxy/`)

- Entry point `index.py` parses the API Gateway event (`router.py`), validates input (`validation.py`), and calls one handler in `handlers/`.
- `db_connection.py` keeps one `psycopg2` connection pool per Lambda execution environment (`minconn=1`, `maxconn=5`, `connect_timeout=10`). The database sits behind a connection-limited proxy, so the pool size times the Lambda concurrency must stay below the proxy's connection limit, and the connect timeout keeps a slow database from holding invocations until the Lambda timeout.
- Credentials come from the Secrets Manager secret in `DATABASE_SECRET_ARN`. Never log or return them.
- `handlers/opportunities_handler.py` reads and writes the column `opportunities.account_name` in its SELECT, INSERT, and UPDATE statements and maps it to the API field `accountName`.

## Database seed function (`backend/database/seed-function/`)

- Creates the schema (`CREATE TABLE accounts`, `team_members`, `industries`, `opportunities`) and loads seed rows.
- Owns the column names that the proxy handlers query. Renaming or dropping a column here (for example `opportunities.account_name`) breaks every handler query that still uses the old name; change both in the same commit.

## Queue consumer Lambda (`backend/queue-consumer/`)

- TypeScript SQS consumer that processes CRM notification messages in batches and reports per-message failures so SQS retries them.

## Event processor Lambda (`backend/target-lambda/`)

- TypeScript function that logs and counts CRM pipeline events.

## IAM (`infra/`)

- `lambda-iam.tf` defines the proxy Lambda's execution role: `secretsmanager:GetSecretValue` on the database secret only, `s3:GetObject` on objects in the images bucket only, and `logs:CreateLogStream` and `logs:PutLogEvents` on the function's own log group. Wildcard actions or resources in this policy are a privilege escalation risk.

## Tests

- `make test` byte-compiles `backend/` and runs `tests/` (pytest, no network or AWS access).
