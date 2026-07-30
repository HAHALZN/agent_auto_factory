# V2 security model

The browser reaches only Web and Control API. Algorithm, Runtime, Capability
Runtime, databases, Redis, and object storage are internal services. Control
uses short-lived, audience-, workspace-, request-, and operation-scoped service
tokens when calling internal APIs.

Every workspace transaction sets `app.workspace_id`, and RLS is forced on
workspace-owned control/runtime tables. Request-body workspace IDs never grant
authority. Capability execution is allowed only when a release reference
resolves to exactly one verified/stable Capability Package member whose version
and optional content hash match the release lock.

Risk policy is evaluated in planning and re-evaluated by the shared execution
policy at release, sandbox, and production execution. Feedback and model output
cannot bypass permissions, approvals, package status, external-transfer policy,
or the allowlist. Destructive capabilities require a declared approval and a
locked allowed risk decision. Approval-required capabilities receive a runtime
human-task gate.

Completed node outputs are checkpointed and capability invocation IDs are
deterministic per run/node, preventing duplicate side effects across retries.
Secrets remain references resolved by the Capability Runtime and must not enter
graphs, releases, events, or logs.

Production requires TLS/OIDC, provisioned memberships, rotated credentials,
private internal ports, reviewed immutable packages, egress controls, and a
tested PostgreSQL/MinIO backup and recovery procedure.
