# Gate 10 — Functional Wiring Re-Verification (v1.2.0)

Date: 2026-12-25
Artifact under test: `../generated/design.yml`
Artifact revision: md5 `865a7fef956577b59d8a38c99004d906`, 260385 bytes, version `v1.2.0`.
Meshery server: `v1.0.71`, `PROVIDER=Local`, context `073aa6d8f9ed17503d2ae6ba6731d7e8`
(`kind-ai-native`).
Target cluster: `kind` cluster `ai-native` (kindest/node `v1.37.0`, Kubernetes `v1.37`).

## Verdict

**PASS.** All **40 of 40** native components apply with zero failures, and the wired
resources now work together: StatefulSets mount and bind their PVCs, Services select
pods and resolve endpoints, workloads consume their Secrets/ServiceAccounts,
NetworkPolicies land in `ns-ai-state` (not `default`), and the admission policy
actually denies unlabelled workloads in the governed namespaces. All workload pods
(including Prometheus and Alertmanager) reach Ready.

## What changed since Gate 9

- Functional wiring across the native components: selectors, container ports, volume
  mounts, Secret-backed env, ServiceAccount usage, RBAC rules/subjects, PDB selectors
  and budgets, ResourceQuota/LimitRange values, PriorityClass values and assignment,
  ConfigMap/Secret data, Ingress backend, ServiceMonitor selector/port, and
  NetworkPolicy rules.
- `NetworkPolicy` is explicitly scoped to `ns-ai-state` via
  `configuration.metadata.namespace`. The catalog incorrectly marks NetworkPolicy
  cluster-scoped; Meshery's deploy path honours an explicit namespace, so both
  policies now land in `ns-ai-state` instead of `default`.
- `vap-required-labels` now has a real enforcing CEL rule requiring
  `app.kubernetes.io/part-of=ai-native-platform` on Deployment/StatefulSet writes,
  and `vapb-ai-runtime` scopes the binding to `runtime`/`state` via
  `spec.matchResources.namespaceSelector`.
- Design version bumped from `v1.0.0` to `v1.2.0`.

## Method

Clean apply target namespaces/resources, then the same server path Gate 9 used:

```
POST http://127.0.0.1:9081/api/pattern/deploy?contexts=073aa6d8f9ed17503d2ae6ba6731d7e8
Content-Type: application/json
{"patternFile": "<generated/design.yml>", "patternID": "2e01feac-75a1-5108-a272-396601942366"}
```

The design was applied over a cluster cleaned of the previous run's namespaces,
`default` NetworkPolicies, cluster-scoped `PriorityClass` and VAP/VAP binding.

## Result

| Field | Value |
|---|---|
| HTTP status | 200 |
| Response time | 143.4 s |
| Summary entries | 46 |
| Unique components applied | **40** |
| Unique component failures | **0** |

### Runtime state after apply

- `ns-ai-control`: `deploy-meshery-control` 1/1 Running; `svc-meshery-control` endpoints
  `10.244.0.16:8080`; both Secrets mounted under `/etc/ai-platform/{broker,registry}`
  inside the pod.
- `ns-ai-state`: `sts-postgres` 1/1 Ready, `sts-redis` 1/1 Ready; both Services resolve
  endpoints; `pvc-postgres` (5Gi) and `pvc-redis` (1Gi) **Bound**;
  `pdb-sts-postgres`/`pdb-sts-redis` active; `pg_isready` reports accepting connections;
  `redis-cli -a redis ping` returns `PONG`.
- `ns-ai-observability`: `otel-collector` 1/1 Running, Prometheus 2/2 Running,
  Alertmanager 2/2 Running; `sm-platform` and `promrule-platform-slo` applied.
- NetworkPolicies: `netpol-default-deny` and `netpol-ai-allowlist` both in
  `ns-ai-state`.
- Admission policy enforcement verified with server-side dry-run:
  - Deployment without `app.kubernetes.io/part-of` in `ns-ai-state` → **denied** by
    `vap-required-labels`/`vapb-ai-runtime`.
  - Same Deployment with the label in `ns-ai-state` → **allowed**.
  - Unlabelled Deployment in `ns-ai-control` → **allowed** (control plane exempt).

### Note on live NetworkPolicy data-plane testing

The local `kind` cluster uses the default kindnet CNI, which does not enforce
NetworkPolicy rules. Policy structure and the intended allow/deny matrix are therefore
validated by `validation/tools/simulate.py` (17/17 checks), while this gate verifies the
policies are accepted by the API server and land in the intended namespace. Use a
policy-enforcing CNI (Calico/Cilium) to observe the data plane.

## Reproduce

```bash
bash deploy.sh
```

Evidence captured in `/tmp/opencode/deploy.json` (46 summary entries, 40 unique success).

### Historical Gate 9

See [`GATE9-REPORT.md`](GATE9-REPORT.md) for the v1.1.0 live deploy record (40/40 apply,
four workload pods 1/1, placeholder wiring).
