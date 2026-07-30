# Contracts

Contracts are the runtime-neutral V2 boundary shared by the thin control API,
the algorithm orchestrator, runtime, capability runtime, and frontend.
`python/agent_contracts/` contains dependency-light Pydantic models,
`schemas/` contains generated session/package/graph/run schemas, and `openapi/`
contains only the active V2 service contracts. Planning internals, persistence,
Blueprints, Proposals, and legacy task contracts do not belong here.
