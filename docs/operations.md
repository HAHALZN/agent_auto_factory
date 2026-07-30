# V2 operations

Start and inspect the active services:

```bash
docker compose up -d --build
docker compose ps
curl --fail http://127.0.0.1:18106/ready
curl --fail http://127.0.0.1:18002/ready
curl --fail http://127.0.0.1:18003/internal/ready
```

If the account was just added to the `docker` group, start a new login session
before running Compose (`newgrp docker` is a temporary shell-only alternative).
The Python base image is configurable through `PYTHON_BASE_IMAGE`; this allows
an organization-managed registry mirror without changing the Dockerfile.

`database-init`, `migrate`, `algorithm-migrate`, and `seed` are one-shot
containers and should exit with code 0. PostgreSQL stores control assets and
runtime checkpoints; the separate Algorithm database stores requirement
revisions, planning projections, drafts, and feedback. MinIO stores immutable
release archives. Redis stores only rebuildable idempotency/cache data.

The V2 database migration retires V1 Builder/Task tables and moves Capability
Packages and Workflow Releases to the `control` schema. Back up an existing V1
database before applying it; V1 design state is intentionally not migrated.

Production must use TLS/OIDC, rotated database/JWT/object-store credentials,
private Runtime and Capability Runtime endpoints, version-locked Capability
Packages, and a PostgreSQL/MinIO backup taken as one consistency set.

Runtime jobs use a PostgreSQL lease queue. A process restart reclaims an expired
lease, reloads the immutable execution request and checkpoint, and does not
repeat a completed capability node. A human task enters `WAITING_USER`; resume
must identify the same node and creates a new queued attempt.
