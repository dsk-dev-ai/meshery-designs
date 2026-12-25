# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.2.0] - 2026-12-25

Functional wiring, offline simulation and visualization release.

### Added

- `validation/tools/simulate.py` — 17 offline checks over namespace scope, Service
  selectors/target ports, StatefulSet service references, PVC mounts, Secret/ConfigMap/
  ServiceAccount references, RBAC, PDBs, PriorityClass, quota/limits, admission-policy
  scope, Ingress/ServiceMonitor targets, annotation graph coverage and a NetworkPolicy
  allow/deny matrix.
- `validation/tools/visualize.py` — deterministic SVG architecture map rendered to
  `docs/images/architecture.svg` and embedded in the README and `docs/DESIGN.md`.
- Tests `tests/test_simulate.py` and `tests/test_visualize.py`, wired into
  `tests/run_all.sh` and the CI artifact-integrity job.
- `validation/GATE10-REPORT.md` — live Meshery + kind re-verification of v1.2.0.
- ADR-017 documenting functional wiring, state-scoped NetworkPolicy and enforcing label
  admission.

### Changed

- Wired the 40 native components into a functioning stack: Service selectors and
  container ports, StatefulSet service names/PVC mounts/Secret-backed env/password
  args, ServiceAccount and PriorityClass assignment, RBAC rules and RoleBinding
  subjects, PDB selectors + `minAvailable`, ResourceQuota/LimitRange values,
  ConfigMap/Secret data, Ingress backend, ServiceMonitor selector/port, Prometheus
  retention and Alertmanager replicas.
- NetworkPolicies now carry real rules and are explicitly scoped to `ns-ai-state`
  (still catalog-faithful `metadata.isNamespaced: false`).
- `vap-required-labels` now enforces the `app.kubernetes.io/part-of=ai-native-platform`
  label on Deployment/StatefulSet writes; `vapb-ai-runtime` narrows the binding to
  `runtime`/`state` via `matchResources.namespaceSelector`.
- Design artifact version bumped to `v1.2.0`.
- Corrected `docs/DESIGN.md`: 4 models (removed stale Sumo Logic row).

### Fixed

- NetworkPolicies no longer land in `default`; both now land in `ns-ai-state`.
- `sm-platform` now selects a labelled Service (`svc-meshery-control`) on its `http`
  port at `/metrics` instead of an unlabelled selector/non-existent `metrics` port.
- Prometheus and Alertmanager reconcile and run alongside the four workload pods.
- PVCs bind (`pvc-redis` 1Gi, `pvc-postgres` 5Gi) and mount into their StatefulSets.
- Admission enforcement verified live: unlabelled Deployment denied in governed
  namespaces, allowed when labelled, control namespace exempt.

## [1.1.0] - 2026-10-19

Second release. Everything that landed after `v1.0.0`: the stack now **runs** on a real cluster, the
repo is fully licensed and CI-gated, and a new `gateway-api` model has been contributed upstream.

### Changed

- Use the real, publicly pullable workload images (Meshery, OpenTelemetry Collector, Redis,
  PostgreSQL) instead of the `pause` placeholder, and a real PrometheusRule expression. The stack now
  **runs** — all four workload pods reach `1/1` — not just applies. See ADR-015.

### Added

- `docs/PLAYING_WITH_MESHERY.md` — hands-on exercise against a live Meshery v1.0.71 server: register
  the new `gateway-api` model and run the design through the server-side relationship/policy engine
  (62 policy actions). See ADR-016.
- Upstream contribution: a new **`gateway-api`** model with the Gateway API v1.6.3 components
  (`Gateway`, `GatewayClass`, `HTTPRoute`, `GRPCRoute`, `ReferenceGrant`, `BackendTLSPolicy`),
  submitted as [meshery/meshery#22452](https://github.com/meshery/meshery/pull/22452). Once merged,
  designs can use modern `Gateway`/`HTTPRoute` instead of the legacy `Ingress`.

### Fixed

- Corrected the `styles.svg*` fidelity figure in `GATE1-REPORT.md` (109 fields, not 106).

## [1.0.0] - 2026-10-18

First release. The `ai-native-platform` Meshery design: 66 components and 113 relationships across
four namespaces, generated deterministically and verified offline, through a live Meshery server, and
against a live Kubernetes cluster.

### Added

- `ai-native-platform` design: 66 components (40 native, 26 annotation), 113 relationships
  (61 hierarchical, 52 edge), 226 selector entries, 166 patch entries, 31 namespace-membership
  relationships, over 4 referenced models.
- Deterministic generator (`validation/tools/gen.py`); reruns produce a byte-identical artifact.
- Validation tooling and gates:
  - `verify.py` — offline structural and catalog-fidelity checks (28 checks).
  - `gate1.py` — strict Draft-07 schema gate against the shipped Meshery schema.
  - `tests/run_all.sh` — full harness.
- `deploy.sh` — regenerate, validate, deploy to a live cluster, and assert 40/40.
- CI (`.github/workflows/ci.yml`): an artifact-integrity job and a reproduce-from-pinned-catalog job.
- Documentation: `README.md`, `docs/`, `spec/`, and validation reports `GATE1`, `GATE2`, `GATE8`,
  `GATE9`.
- `LICENSE` (Apache-2.0) and `NOTICE`.

### Changed

- Model the OpenTelemetry Collector as a `kubernetes` `Deployment` (was `sumologic`
  `OpenTelemetryCollector`, which the registry does not ship). See ADR-010.
- Use the registered `Section` annotation for environment grouping (was meshery-core `Environment`,
  which the registry never registers).
- `displayName` carries the instance name (the resource `metadata.name`), not the component kind.
- Emit the resolved `configuration.metadata.namespace` on each namespaced component.

### Fixed

- Every component now carries the minimum configuration the Kubernetes API server accepts
  (container images, Service ports, PVC storage, Ingress rules, admission-policy and rule fields), so
  the design deploys **40/40 with zero failures** (was 34/40). See ADR-015 and `GATE9-REPORT.md`.
- Added the missing namespace-membership links for the two `PodDisruptionBudget`s.
- Corrected the `styles.svg*` fidelity figure in `GATE1-REPORT.md` (109 fields, not 106).

### Known limitations

- Sizing and policy values (ports, PVC storage, the Postgres password, alert thresholds) are
  placeholders; replace them for a production deploy.
- The two `NetworkPolicy` objects land in `default` (the catalog marks `NetworkPolicy`
  `isNamespaced: false`).
- The Meshery Playground sandbox cannot deploy (shared read-only service account); deploy to your own
  cluster instead.

[1.2.0]: https://github.com/dsk-dev-ai/meshery-designs/releases/tag/v1.2.0
[1.1.0]: https://github.com/dsk-dev-ai/meshery-designs/releases/tag/v1.1.0
[1.0.0]: https://github.com/dsk-dev-ai/meshery-designs/releases/tag/v1.0.0
