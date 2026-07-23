# Contracts

Contracts are the neutral boundary shared by frontend, backend, and algorithm
code. `python/agent_contracts/` contains dependency-light Pydantic models,
`schemas/` contains exported JSON Schemas, and `openapi/` contains generated
service contracts. This area must not contain persistence or business logic.
