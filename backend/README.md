# Backend

The backend is the business control plane. It owns authentication, workspace
authorization, Build/Run lifecycle, user-facing APIs, the BusinessTask state
machine, its outbox/inbox, and projection of algorithm results into business
entities. Frontend code only calls these services.

Backend services communicate with the Algorithm API through `agent_contracts`
and short-lived service JWTs. They do not import algorithm implementations,
read the algorithm database, or consume the algorithm Redis queue. Legacy
Prefect, runner, and capability-worker paths are retained behind feature flags
for staged migration only.
