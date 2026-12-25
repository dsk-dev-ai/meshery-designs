# Meshery Designs — AI-Native Platform

[![CI](https://github.com/dsk-dev-ai/meshery-designs/actions/workflows/ci.yml/badge.svg)](https://github.com/dsk-dev-ai/meshery-designs/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/dsk-dev-ai/meshery-designs.svg)](https://github.com/dsk-dev-ai/meshery-designs/releases)

A research-grade, deterministic Meshery design that models an **AI-native platform** — fully specified, validated offline, and proven to **deploy and run** on a real Kubernetes cluster.

## Why this repo?

- **Proven deployment:** 40/40 components apply with zero failures on a real `kind` cluster. All four workload pods (`meshery-control`, `otel-collector`, `sts-redis`, `sts-postgres`) reach `1/1`.
- **Deterministic by construction:** regenerating from `spec_data.py` + `gen.py` yields a byte-identical `generated/design.yml`.
- **Reproducible validation:** 28 structural checks + strict Draft-07 schema gate pass; CI re-fetches pinned Meshery models/schemas and re-verifies byte-identity.
- **Functionally wired:** Services select pods and ports, StatefulSets mount and bind PVCs and consume Secrets, RBAC binds identities with real rules, PDBs/quota/limits/admission policy are enforced, and NetworkPolicies are scoped to `ns-ai-state`. The stack runs, not just applies. See [ADR-015](spec/ARCHITECTURAL_DECISIONS.md#adr-015--admission-valid-configuration-with-real-workload-images) and [ADR-017](spec/ARCHITECTURAL_DECISIONS.md#adr-017--functional-wiring-state-scoped-network-policy-and-enforcing-label-admission).
- **Simulated and visualised:** 17 offline checks cover wiring, policy evaluation and NetworkPolicy allow/deny flows; `generated/design.yml` renders to a deterministic SVG architecture map. See [Simulation and Visualization](#simulation-and-visualization).
- **Upstream contribution:** a new **`gateway-api`** model (Gateway API v1.6.3) was contributed to Meshery ([meshery/meshery#22452](https://github.com/meshery/meshery/pull/22452)). See [ADR-016](spec/ARCHITECTURAL_DECISIONS.md#adr-016--contribute-a-gateway-api-model-upstream).

## Design at a Glance

| Metric | Value | Notes |
|---|---|---|
| **Components (total)** | 66 | 40 native + 26 annotation |
| **Relationships** | 113 | 61 semantic + 52 annotation |
| **Selectors / Patches** | 226 / 166 | generated deterministically |
| **Namespace mutators** | 31 | hierarchical `ns_of` edges |
| **Models referenced** | 4 | `kubernetes`, `meshery-core`, `meshery-operator`, `kube-prometheus-stack` |
| **Namespaces** | 4 | `ns-ai-control`, `ns-ai-runtime`, `ns-ai-state`, `ns-ai-observability` |
| **Simulation checks** | 17 | wiring, policy, admission, NetworkPolicy flows |

![Architecture overview](docs/images/architecture.svg)

The 40 native components (annotations describing intent omitted):

```mermaid
flowchart LR
  subgraph cluster["Cluster scope"]
    NSC["Namespaces<br/>control · runtime · state · observability"]
    PCCC["pc-ai-critical<br/>PriorityClass"]
    VAPC["vap-required-labels<br/>+ vapb-ai-runtime"]
    NETC["netpol-default-deny<br/>netpol-ai-allowlist"]
  end

  subgraph ctl["ns-ai-control"]
    ING["ingress-ai-platform"]
    SVC["svc-meshery-control"]
    DEP["deploy-meshery-control"]
    SEC1["sec-broker-endpoint<br/>sec-registry-creds"]
    RBAC1["sa / role / rb-ai-control"]
    OPS1["broker · meshsync"]
  end

  subgraph run["ns-ai-runtime"]
    CM["cm-agent-runtime<br/>cm-model-router"]
    QL["quota-ai-runtime<br/>limits-ai-runtime"]
  end

  subgraph st["ns-ai-state"]
    SVCS["svc-postgres · svc-redis"]
    STS["sts-postgres · sts-redis"]
    PVC["pvc-postgres · pvc-redis"]
    PDB["pdb-sts-postgres<br/>pdb-sts-redis"]
    SEC2["sec-state-creds<br/>sa / role / rb-ai-state"]
  end

  subgraph obs["ns-ai-observability"]
    OTEL["otel-collector"]
    PROM["prometheus"]
    RULE["promrule-platform-slo"]
    AM["alertmanager"]
    SM["sm-platform"]
  end

  ING --> SVC --> DEP
  CM --> DEP
  SEC1 --> DEP
  SVCS --> STS
  PVC --> STS
  PDB --> STS
  SEC2 --> STS
  PCCC --> STS
  PROM --> SM
  SM --> SVC
  SM --> SVCS
  PROM --> RULE
  PROM --> AM
```

## Quickstart

**Prerequisites:** Python 3.10+, `kubectl`, `docker`, a local Meshery server (`mesheryctl`) or access to a Kubernetes cluster with Meshery context, and the design's native CRDs (`kube-prometheus-stack`, `meshery-operator`) installed.

### 1. Clone and inspect

```bash
git clone https://github.com/dsk-dev-ai/meshery-designs.git
cd meshery-designs
cat generated/design.yml | head -15
```

### 2. Regenerate (deterministic)

```bash
python3 validation/tools/gen.py generated/design.yml
```

### 3. Validate offline

```bash
export MESHER_MODELS_ROOT=/home/dsk/opensource_new_programs/meshery/models
export MESHER_SCHEMAS=/home/dsk/go/pkg/mod/github.com/meshery/schemas@v1.3.37/schemas/constructs
python3 validation/tools/verify.py generated/design.yml
python3 validation/tools/gate1.py  generated/design.yml /tmp/gate1
python3 validation/tools/simulate.py generated/design.yml   # 17 wiring/policy checks
python3 validation/tools/visualize.py generated/design.yml  # deterministic SVG (docs/images/architecture.svg)
bash tests/run_all.sh
```

All checks must be green.

### 4. Deploy to a live cluster (proven)

```bash
bash deploy.sh
```

`deploy.sh` regenerates, runs offline gates, deploys via a local Meshery server, and asserts **40/40** components apply with zero failures. On success, it prints the applied inventory. All workload pods reach `1/1` (Prometheus and Alertmanager `2/2`), PVCs bind, and the admission policy denies unlabelled workloads in governed namespaces. See [GATE10-REPORT.md](validation/GATE10-REPORT.md) for the v1.2.0 live run and [GATE9-REPORT.md](validation/GATE9-REPORT.md) for the v1.1.0 history.

## Simulation and Visualization

The offline simulator parses `generated/design.yml` and validates the deployment and security model without a cluster:

```bash
python3 validation/tools/simulate.py generated/design.yml
python3 validation/tools/simulate.py generated/design.yml --json
```

It checks namespace scope, Service selectors and target ports, StatefulSet service references, PVC mounts, Secret/ServiceAccount references, RBAC, PDBs, PriorityClass, quota/limits, admission-policy scope, Ingress and ServiceMonitor targets, and a NetworkPolicy allow/deny matrix (control/observability → state stores allowed; other namespaces denied; state → DNS allowed; state → control denied).

The visualizer renders the component map deterministically (no timestamps or random IDs):

```bash
python3 validation/tools/visualize.py generated/design.yml   # writes docs/images/architecture.svg
python3 tests/test_visualize.py                               # asserts the committed SVG is current
```

The generated diagram is embedded above and in [docs/DESIGN.md](docs/DESIGN.md).

## Repository Layout

```text
generated/     Generated Meshery design artifact (do not edit by hand)
spec/          Architectural decisions, components, and spec data
validation/    Gates, tooling (gen.py, verify.py, gate1.py, simulate.py, visualize.py), reports
docs/          User-facing docs: QUICKSTART, ARCHITECTURE, VALIDATION, TROUBLESHOOTING, PLAYING_WITH_MESHERY
tests/         Reproducibility, simulation and visualization harness
reports/       Research/reconnaissance material
deploy.sh      End-to-end deploy + verification script
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — system structure, namespaces, models
- [Design](docs/DESIGN.md) — the `ai-native-platform` design details
- [Validation](docs/VALIDATION.md) — all gates explained
- [Quickstart](docs/QUICKSTART.md) — step-by-step usage
- [Playing with Meshery](docs/PLAYING_WITH_MESHERY.md) — live server exercise + policy evaluation evidence
- [Gate 10](validation/GATE10-REPORT.md) — v1.2.0 functional wiring + live re-verification
- [TROUBLESHOOTING](docs/TROUBLESHOOTING.md) — common issues
- [Architectural Decisions](spec/ARCHITECTURAL_DECISIONS.md) — ADR-001 through ADR-017

## CI, Artifacts, and Versioning

- **CI:** `.github/workflows/ci.yml` runs an **artifact-integrity** job (structural checks, simulation, visualization freshness) and a **reproduce-from-pinned-catalog** job (rebuilds from pinned models/schemas and asserts byte-identity). All jobs must pass.
- **Determinism:** `generated/design.yml` md5 is stable. Any PR that changes it must include the regenerated output from the same spec; the architecture SVG is regenerated from the same artifact and checked by test.
- **Releases:** [Releases](https://github.com/dsk-dev-ai/meshery-designs/releases) include `generated/design.yml` as an asset. Current design version: **v1.2.0** (see [CHANGELOG](CHANGELOG.md)).
- **Upstream:** Gateway API model contributed to [meshery/meshery#22452](https://github.com/meshery/meshery/pull/22452).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). **Never edit `generated/design.yml` by hand** — change `spec/` or `validation/tools/spec_data.py` + `gen.py`, regenerate, and run all gates. DCO sign-off is required.

## Meshery Community

Join the Meshery community to learn, contribute, and grow with cloud native practitioners.

- [#newcomers in Slack](https://slack.meshery.io/) — Introduce yourself and meet others.
- [Community Handbook](https://docs.meshery.io/project/community) — Overview of how the community works.
- [Community Calendar](https://meshery.io/calendar) — Join meetings and events.
- [Community YouTube](https://www.youtube.com/@mesheryio) — Watch recordings and tutorials.
- [Meshery Playground](https://play.meshery.io/) — Explore cloud native concepts and Kubernetes in your browser.
- [Meshery Catalog](https://meshery.io/catalog) — Browse and publish designs to the Meshery Catalog.
- [Contributor Training](https://docs.meshery.io/project/contributing) — Self-paced training for contributors.
- [Become a Certified Meshery Contributor (CMC)](https://meshery.io/certification) — Validate your technical proficiency.

## License & Notices

- [Apache-2.0 License](LICENSE)
- [NOTICE](NOTICE)
- [CHANGELOG](CHANGELOG.md)
