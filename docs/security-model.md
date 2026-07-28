# Security model

## Trust boundaries

The browser reaches only Web, Builder API, and Runtime API. Capability Worker,
PostgreSQL, Redis, MinIO API, and Prefect API are internal deployment services.
Runtime accepts a published Solution identity and validated input, never an
arbitrary graph or executor name. Worker accepts only an Invocation persisted by
Runtime and authenticated by an audience- and invocation-scoped token whose
lifetime is at most 60 seconds.

Every Workspace-owned transaction sets `app.workspace_id`. PostgreSQL row-level
security is forced on protected tables, while service code independently checks
membership and resource identity. Builder, Runtime, Worker, and migration users
have distinct database roles. A path or request-body Workspace identifier never
grants authority.

## Primary threats and controls

Cross-Workspace object guessing is contained by membership checks, RLS, and
Workspace-scoped object keys. Manifest tampering is contained by strict Pydantic
contracts, canonical SHA-256 values, append-only revisions, immutable releases,
and Solution Locks that pin capability versions, executor references, production
image digests, and every release resource hash.

Unreviewed code execution is contained because Worker has an in-image executor
allowlist and never installs packages dynamically. Agents receive explicit
capability allowlists. Bounded condition AST nodes support only
`exists/eq/in/and/or/not`; arbitrary expressions, loops, and client code are
rejected.

Duplicate side effects are contained by request idempotency, persisted
Invocation identity, and database uniqueness. Capabilities declaring write or
external effects must declare keyed/inherent idempotency and either approval or
compensation. Independent release approval is enforced by rejecting the
submitter as reviewer.

Artifact attacks are reduced through filename canonicalization, a 100 MiB
streaming limit, extension/content inspection, metadata and object SHA-256
checks, private object storage, and short-lived signed downloads. Virus scanning
and sandboxed document rendering are not v1 controls; deployment policy should
therefore restrict upload access to trusted internal users.

Sensitive-data leakage is reduced by recursive event redaction, public output
schema projection, reference-only secrets, HttpOnly cookies, and structured
errors that omit raw input. Operational log review remains mandatory because
dependency libraries can introduce new logging behavior.

Model credentials are deployment secrets, never Solution data. A versioned
Model Profile stores setting references and data policy. Model output is
schema-validated; failure produces a bounded fallback, and the model cannot
modify the deterministic risk assessment.

## Production gate

Do not expose the default Compose values to an untrusted network. Production
requires TLS, OIDC mode, provisioned memberships, rotated credentials, a signed
and reviewed Worker image with Registry digest, restricted internal ports,
clinical sign-off on published clinical releases, and a verified
PostgreSQL/MinIO backup set. The v1
deployment does not claim multi-node availability, network egress policy,
malware scanning, or automated disaster recovery.
