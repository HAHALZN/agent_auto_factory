# Algorithm

The algorithm area is an independently deployable execution plane. Its internal
API owns algorithm-task idempotency and state; its outbox publishes work to an
isolated Redis Stream; workers lease tasks, heartbeat, retry, persist node-level
capability execution, and send idempotent callbacks to the business control
plane.

`algorithm/core` and `algorithm/runtime_engine` remain persistence-free.
FastAPI, SQLAlchemy, Redis, and callback adapters are confined to
`algorithm/services` and `algorithm/workers`. No algorithm component has
business-database credentials.
