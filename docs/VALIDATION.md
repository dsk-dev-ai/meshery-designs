# Validation

The repository uses multiple validation gates to verify the generated Meshery design.

## Gate 1 — Structural Validation

**PASS**

Gate 1 validates the generated artifact against Meshery catalog and schema expectations.

Key checks include:

- 66 components
- 113 relationships
- catalog resolution
- selector integrity
- relationship patch integrity
- known upstream schema exceptions
- unexpected exception detection

Report:

`validation/GATE1-REPORT.md`

## Gate 2 — Strict Revalidation

**FAIL with documented upstream exceptions**

Gate 2 performs deeper round-trip and schema analysis.

The primary issue is an upstream contradiction between the ModelDefinition schema and the corresponding Go serialization structure.

Reports:

- `validation/GATE2-REPORT.md`
- `validation/GATE2-EXCEPTIONS.md`

## Runtime Persistence Integrity

Meshery intentionally dehydrates parts of a pattern before persistence and hydrates registry-backed data during retrieval.

This explains several strict schema findings that do not represent loss of the authored structural design.

## Offline Deployment Simulation (`simulate.py`)

**PASS — 17/17 checks**

`validation/tools/simulate.py` parses the generated artifact and simulates the deployment
and security model without a cluster:

- namespace scope for all 40 native components;
- Service selectors, target ports and in-namespace endpoints;
- StatefulSet service references/self-selection, PVC mounts and storage requests;
- ServiceAccount/ConfigMap/Secret/key references;
- RBAC rules, RoleRefs and ServiceAccount subjects;
- PDB selectors/budgets, PriorityClass value and assignment;
- ResourceQuota/LimitRange values;
- ValidatingAdmissionPolicy label rule and `matchResources.namespaceSelector` scope;
- Ingress backends and ServiceMonitor selector/port;
- NetworkPolicy allow/deny matrix (control/observability → state stores allowed,
  other namespaces denied, state → DNS allowed, state → control denied);
- relationship-graph participation (free-standing Comment notes excluded).

Run with `python3 validation/tools/simulate.py generated/design.yml` (add `--json` for
machine-readable output).

## Visualization (`visualize.py`)

`validation/tools/visualize.py` deterministically renders `generated/design.yml` to
`docs/images/architecture.svg` (no timestamps or random IDs). `tests/test_visualize.py`
asserts the committed SVG is current.

## Gate 10 — Live Re-Verification (v1.2.0)

Applied the v1.2.0 artifact to the `kind` cluster through Meshery v1.0.71: **40/40**
components applied, all pods Ready (Meshery control, Redis, PostgreSQL, OTel Collector,
Prometheus, Alertmanager), PVCs Bound, NetworkPolicies in `ns-ai-state`, and live
admission checks confirming the label policy allows labelled/control-exempt workloads and
denies unlabelled workloads in governed namespaces.

Report: `validation/GATE10-REPORT.md`.

## Gate 8 — Live Meshery Verification

Gate 8 was executed against a locally running Meshery server.

Verified:

- live design import
- persistence
- retrieval
- 66/66 component IDs
- 113/113 relationship IDs
- 226/226 selector entries
- 166/166 patch records
- 31/31 namespace mutator entries

Report:

`validation/GATE8-REPORT.md`

## Gate 8 Scope

Gate 8 verifies import, persistence, retrieval, and deep design integrity.

It does **not** claim:

- production rendering
- production runtime behavior
- production observability behavior

Full Kubernetes cluster deployment is covered separately by Gate 9 (v1.1.0) and Gate 10
(v1.2.0).

## Gate 9 — Live Kubernetes Cluster Deploy

Gate 9 was executed against a real `kind` cluster (`ai-native`, Kubernetes v1.37) through a locally
running Meshery server.

Verified:

- all 40 native components apply with **zero failures**
- designed resource names
- designed namespaces for every namespaced resource
- cluster-scoped resources remain cluster-scoped

Reports:

- `validation/GATE9-REPORT.md` — v1.1.0 first live deploy
- `validation/GATE10-REPORT.md` — v1.2.0 functional wiring re-verification

### Gate 9 Scope

Gate 9 verifies that the design is accepted by the Kubernetes API server, materialises as the
intended resources, and that the workloads run (all four workload pods reach `1/1` with real
images). It does **not** claim:

- production rendering or runtime behavior
- that the sizing and policy values (ports, PVC storage, the Postgres password, alert thresholds)
  are production values (see ADR-015)
- production observability behavior
