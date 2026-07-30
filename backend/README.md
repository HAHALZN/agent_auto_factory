# Backend V2

The backend is a thin control and execution boundary, not a planning service.

- `control_api` owns authentication, workspace authorization, Capability
  Package registration, artifact/release persistence, and runtime triggers.
- `runtime_api` owns Graph IR compilation, durable runs, events, checkpoints,
  and human-task pause/resume.
- `capability_worker` invokes version-locked package members.

Requirement interpretation, candidate retrieval, risk selection, and graph
topology are forbidden in backend services and live only in the Algorithm
Orchestrator.
