# Contracts

* `openapi/<service>.v1.yaml` – public REST APIs, generated from the FastAPI routers with
  `scripts/generate-contracts.sh`. CI fails if they drift from the code.
* `events/*.schema.json` – JSON Schemas for the Redis Streams events (`events:<type>`).
* `proto/inventory.v1.proto` – message shapes for the inventory internal API.
