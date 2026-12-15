# D017: Observability platform and telemetry topology

Status: **Open**. Explicitly recorded as a decision point on 2026-12-07.
Logging, metrics and alerting are required; tooling and deployment placement
have not been selected.

## Decision to make

Evaluate an OpenTelemetry-based approach, Datadog, or a combination. Select
collection, storage, querying and alerting capabilities together with their
operational ownership and network requirements.

[OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/) provides
instrumentation, collection and export rather than an observability storage or
alerting backend. An OpenTelemetry-based choice therefore also needs backend
and alerting decisions. The options can be combined:
[Datadog supports ingesting OpenTelemetry data](https://docs.datadoghq.com/opentelemetry/setup/).
Neither a combination nor a separate self-managed backend is selected here.

## Network requirements and boundaries

- Restrict collection, ingestion and query access to approved sources,
  destinations and purposes. A candidate product is not an approved egress
  destination until its required endpoints and permissions are defined.
- Preserve regional Control isolation. Shared telemetry collection must not
  provide transit between regional gateway groups.
- Encrypt all inter-datacenter Control telemetry under D001. Preserve required
  endpoint verification and protect telemetry credentials.
- Retain the requirement to diagnose network failures without collecting
  application payloads or credentials in network telemetry.

The existing [Control service matrix](../production/control-network.md),
especially CN10 and B07, records the observability dependency without selecting
a collection topology or backend location. The earlier question about central
DFW logging/monitoring remains unanswered; central DFW placement is not accepted.

## Follow-up work

- Decide collector/agent topology and backend placement, including whether a
  managed external service is permitted and what private or controlled egress
  paths it requires.
- Specify signal sources, collection direction, protocols, endpoints,
  authentication and access to dashboards, queries and alerts.
- Define handling of sensitive data, retention, capacity, sampling where
  appropriate, and delivery-loss/backpressure behavior.
- Define regional buffering, if needed, its bounds and recovery behavior.
  Do not assume unlimited buffering or guaranteed lossless delivery.
- Define alerts and behavior during telemetry outages. Keep operational
  telemetry, security audit requirements and mandatory session recordings
  distinct; telemetry tool selection does not change recording policy.
- Compare deployment, upgrades, storage, HA, costs and recovery work. Call out
  additional collectors or self-managed backends as operational complexity.

## Outcome

No platform, backend location, collection topology or telemetry-outage policy
selected. Resolve this decision alongside [D001](network-requirements.md)
before finalizing telemetry network rules. Implementation and validation remain
outstanding.
