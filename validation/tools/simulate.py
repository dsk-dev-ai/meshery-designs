#!/usr/bin/env python3
"""Offline simulation of the ai-native-platform design.

Parses generated/design.yml and simulates the deployment and security model:
namespace scoping, workload wiring, service selection, storage, RBAC,
PodDisruptionBudgets, quotas, the admission policy, ServiceMonitor targeting,
and NetworkPolicy traffic decisions. Exits non-zero if any check fails.
"""
import argparse
import json
import sys

import yaml

CLUSTER_SCOPED = {
    "Namespace",
    "PriorityClass",
    "ValidatingAdmissionPolicy",
    "ValidatingAdmissionPolicyBinding",
}
WORKLOAD_KINDS = {"Deployment", "StatefulSet"}


def labels_of(node):
    return (node or {}).get("labels") or {}


class Design:
    def __init__(self, path):
        with open(path) as fh:
            self.doc = yaml.safe_load(fh)
        self.components = self.doc.get("components", [])
        self.by_name = {c["displayName"]: c for c in self.components}
        self.native = [c for c in self.components if not c["metadata"]["isAnnotation"]]
        self.annotations = [c for c in self.components if c["metadata"]["isAnnotation"]]
        self.relationships = self.doc.get("relationships", [])

    def kind(self, comp):
        return comp["component"]["kind"]

    def cfg(self, comp):
        return comp.get("configuration") or {}

    def ns(self, comp):
        return (self.cfg(comp).get("metadata") or {}).get("namespace") or ""

    def names(self, kinds):
        return [c for c in self.native if self.kind(c) in kinds]

    def workloads(self):
        return self.names("Deployment StatefulSet".split())

    def pod_labels(self, comp):
        tmpl = (self.cfg(comp).get("spec") or {}).get("template") or {}
        return labels_of(tmpl.get("metadata"))

    def pod_spec(self, comp):
        tmpl = (self.cfg(comp).get("spec") or {}).get("template") or {}
        return tmpl.get("spec") or {}

    def container_ports(self, comp):
        out = []
        for c in self.pod_spec(comp).get("containers") or []:
            for p in c.get("ports") or []:
                out.append(p)
        return out

    def namespaces(self):
        return {c["displayName"]: c for c in self.names("Namespace".split())}

    def matching_pods(self, namespace, selector):
        if selector is None:
            return []
        match = selector.get("matchLabels") or {}
        if not match:
            return [w for w in self.workloads() if self.ns(w) == namespace]
        return [
            w for w in self.workloads()
            if self.ns(w) == namespace
            and all(self.pod_labels(w).get(k) == v for k, v in match.items())
        ]

    def labels_match(self, have, selector):
        if not selector:
            return True
        return all(have.get(k) == v for k, v in (selector.get("matchLabels") or {}).items())

    def namespace_labels(self, ns_name):
        ns = self.namespaces().get(ns_name)
        if not ns:
            return {"kubernetes.io/metadata.name": ns_name}
        return {"kubernetes.io/metadata.name": ns_name, **labels_of(self.cfg(ns).get("metadata"))}


def evaluate_namespace_selector(d, ns_name, selector):
    if selector is None:
        return True
    labels = d.namespace_labels(ns_name)
    if "matchLabels" in selector:
        for k, v in (selector.get("matchLabels") or {}).items():
            if labels.get(k) != v:
                return False
    for expr in selector.get("matchExpressions") or []:
        key = expr.get("key")
        op = expr.get("operator")
        values = expr.get("values") or []
        if op == "In" and labels.get(key) not in values:
            return False
        if op == "NotIn" and labels.get(key) in values:
            return False
        if op == "Exists" and key not in labels:
            return False
        if op == "DoesNotExist" and key in labels:
            return False
    return True


def np_selects(comp, namespace, pod_labels):
    if (comp.get("configuration") or {}).get("metadata", {}).get("namespace") != namespace:
        return False
    spec = (comp.get("configuration") or {}).get("spec") or {}
    selector = spec.get("podSelector") or {}
    match = selector.get("matchLabels") or {}
    return all(pod_labels.get(k) == v for k, v in match.items())


def np_rule_matches_port(rule, port, proto):
    ports = rule.get("ports") or []
    if not ports:
        return True
    for p in ports:
        if int(p.get("port", -1)) != int(port):
            continue
        rproto = p.get("protocol") or "TCP"
        if rproto.upper() == str(proto).upper():
            return True
    return False


def np_peer_matches(entry, peer_ns, peer_labels, namespace_labels):
    has_ns = "namespaceSelector" in entry
    has_pod = "podSelector" in entry
    if has_ns:
        ns_sel = entry.get("namespaceSelector") or {}
        if not evaluate_namespace_selector_raw(namespace_labels, ns_sel):
            return False
    if has_pod:
        pod_sel = entry.get("podSelector") or {}
        if not all(peer_labels.get(k) == v for k, v in (pod_sel.get("matchLabels") or {}).items()):
            return False
    return has_ns or has_pod


def evaluate_namespace_selector_raw(labels, selector):
    if selector is None:
        return True
    for k, v in (selector.get("matchLabels") or {}).items():
        if labels.get(k) != v:
            return False
    for expr in selector.get("matchExpressions") or []:
        key = expr.get("key")
        op = expr.get("operator")
        values = expr.get("values") or []
        if op == "In" and labels.get(key) not in values:
            return False
        if op == "NotIn" and labels.get(key) in values:
            return False
        if op == "Exists" and key not in labels:
            return False
        if op == "DoesNotExist" and key in labels:
            return False
    return True


def np_allows(d, src_ns, src_labels, dst_ns, dst_labels, port, proto="TCP"):
    policies = d.names("NetworkPolicy".split())
    dst_policies = [p for p in policies if np_selects(p, dst_ns, dst_labels)]
    src_policies = [p for p in policies if np_selects(p, src_ns, src_labels)]

    def allows_dir(pol_list, direction):
        selecting = [
            p for p in pol_list
            if direction in ((p.get("configuration") or {}).get("spec") or {}).get("policyTypes", [])
        ]
        if not selecting:
            return True
        for p in selecting:
            spec = (p.get("configuration") or {}).get("spec") or {}
            rules = spec.get("ingress" if direction == "Ingress" else "egress") or []
            for rule in rules:
                if not np_rule_matches_port(rule, port, proto):
                    continue
                peers = rule.get("from" if direction == "Ingress" else "to")
                if not peers:
                    return True
                for entry in peers:
                    if direction == "Ingress":
                        peer_ns, peer_labels = src_ns, src_labels
                    else:
                        peer_ns, peer_labels = dst_ns, dst_labels
                    if np_peer_matches(entry, peer_ns, peer_labels, d.namespace_labels(peer_ns)):
                        return True
        return False

    ingress_ok = allows_dir(dst_policies, "Ingress")
    egress_ok = allows_dir(src_policies, "Egress")
    return ingress_ok and egress_ok


def run(d):
    checks = []
    errors = []

    def check(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            errors.append(name + (": " + detail if detail else ""))

    check(
        "counts match the frozen inventory (66 = 40 native + 26 annotation)",
        len(d.components) == 66 and len(d.native) == 40 and len(d.annotations) == 26,
        f"{len(d.components)} / {len(d.native)} / {len(d.annotations)}",
    )
    check(
        "relationship count is 113",
        len(d.relationships) == 113,
        str(len(d.relationships)),
    )

    namespaces = d.namespaces()
    check(
        "four declared namespaces exist",
        set(namespaces) == {"ns-ai-control", "ns-ai-runtime", "ns-ai-state", "ns-ai-observability"},
        ", ".join(sorted(namespaces)),
    )

    bad_scope = []
    for c in d.native:
        kind = d.kind(c)
        ns = d.ns(c)
        if kind in CLUSTER_SCOPED:
            if ns:
                bad_scope.append(f"{c['displayName']}: cluster-scoped with namespace {ns}")
        elif kind == "NetworkPolicy":
            if ns not in namespaces:
                bad_scope.append(f"{c['displayName']}: namespace {ns!r} not declared")
        elif ns not in namespaces:
            bad_scope.append(f"{c['displayName']}: missing declared namespace ({ns!r})")
    check("every native component has valid namespace scope", not bad_scope, "; ".join(bad_scope[:5]))

    # Services -> pods and ports
    service_errors = []
    services = d.names("Service".split())
    for svc in services:
        spec = d.cfg(svc).get("spec") or {}
        selector = {"matchLabels": spec.get("selector") or {}}
        pods = d.matching_pods(d.ns(svc), selector)
        if not pods:
            service_errors.append(f"{svc['displayName']}: selector matches no pods")
            continue
        ports = spec.get("ports") or []
        if not ports:
            service_errors.append(f"{svc['displayName']}: no ports")
        for port in ports:
            target = port.get("targetPort", port.get("port"))
            resolved = False
            for w in pods:
                for cp in d.container_ports(w):
                    if isinstance(target, str) and cp.get("name") == target:
                        resolved = True
                    elif not isinstance(target, str) and cp.get("containerPort") == int(target):
                        resolved = True
            if not resolved:
                service_errors.append(
                    f"{svc['displayName']}: targetPort {target!r} not exposed by selected pods"
                )
    check(
        "all services select running pods and resolve target ports",
        not service_errors,
        "; ".join(service_errors),
    )

    # StatefulSets reference the right headless/ClusterIP service
    sts_errors = []
    for sts in d.names("StatefulSet".split()):
        spec = d.cfg(sts).get("spec") or {}
        svc_name = spec.get("serviceName")
        svc = d.by_name.get(svc_name)
        if not svc or d.kind(svc) != "Service" or d.ns(svc) != d.ns(sts):
            sts_errors.append(f"{sts['displayName']}: serviceName {svc_name!r} not a Service in namespace")
        selector = {"matchLabels": (spec.get("selector") or {}).get("matchLabels") or {}}
        if not d.matching_pods(d.ns(sts), selector) or sts["displayName"] not in [
            w["displayName"] for w in d.matching_pods(d.ns(sts), selector)
        ]:
            sts_errors.append(f"{sts['displayName']}: selector does not select itself")
    check("all StatefulSets reference an in-namespace Service and self-select", not sts_errors, "; ".join(sts_errors))

    # Storage
    storage_errors = []
    pvcs = {c["displayName"]: c for c in d.names("PersistentVolumeClaim".split())}
    mounted_claims = set()
    for w in d.workloads():
        spec = d.cfg(w).get("spec") or {}
        tmpl_spec = d.pod_spec(w)
        volumes = tmpl_spec.get("volumes") or []
        for vol in volumes:
            claim = (vol.get("persistentVolumeClaim") or {}).get("claimName")
            if claim:
                target = pvcs.get(claim)
                if not target or d.ns(target) != d.ns(w):
                    storage_errors.append(f"{w['displayName']}: claim {claim!r} missing in namespace")
                else:
                    mounted_claims.add(claim)
        mounts = []
        for c in tmpl_spec.get("containers") or []:
            mounts.extend(c.get("volumeMounts") or [])
        vol_names = {v.get("name") for v in volumes}
        for m in mounts:
            if m.get("name") not in vol_names:
                storage_errors.append(f"{w['displayName']}: mount {m.get('name')!r} has no volume")
        for pvc_name, pvc in pvcs.items():
            if d.ns(pvc) == d.ns(w) and pvc_name not in mounted_claims:
                continue
    for pvc_name, pvc in pvcs.items():
        if pvc_name not in mounted_claims:
            storage_errors.append(f"{pvc_name}: not mounted by any workload")
        req = ((d.cfg(pvc).get("spec") or {}).get("resources") or {}).get("requests") or {}
        if "storage" not in req:
            storage_errors.append(f"{pvc_name}: no storage request")
    check("all PVCs are mounted by an in-namespace workload and request storage", not storage_errors, "; ".join(storage_errors))

    # Config/Secret/ServiceAccount references
    ref_errors = []
    configmaps = {c["displayName"]: c for c in d.names("ConfigMap".split())}
    secrets = {c["displayName"]: c for c in d.names("Secret".split())}
    sas = {c["displayName"]: c for c in d.names("ServiceAccount".split())}
    for w in d.workloads():
        pod = d.pod_spec(w)
        sa = pod.get("serviceAccountName")
        if sa:
            target = sas.get(sa)
            if not target or d.ns(target) != d.ns(w):
                ref_errors.append(f"{w['displayName']}: serviceAccountName {sa!r} missing in namespace")
        for vol in pod.get("volumes") or []:
            cm = (vol.get("configMap") or {}).get("name")
            if cm:
                target = configmaps.get(cm)
                if not target or d.ns(target) != d.ns(w):
                    ref_errors.append(f"{w['displayName']}: configMap {cm!r} missing in namespace")
            sec = (vol.get("secret") or {}).get("secretName")
            if sec:
                target = secrets.get(sec)
                if not target or d.ns(target) != d.ns(w):
                    ref_errors.append(f"{w['displayName']}: secret {sec!r} missing in namespace")
        for c in pod.get("containers") or []:
            for env in c.get("env") or []:
                ref = (env.get("valueFrom") or {}).get("secretKeyRef")
                if ref:
                    target = secrets.get(ref.get("name"))
                    if not target or d.ns(target) != d.ns(w):
                        ref_errors.append(
                            f"{w['displayName']}: env {env.get('name')}: secret {ref.get('name')!r} missing"
                        )
                        continue
                    keys = set((d.cfg(target).get("stringData") or {}).keys()) | set(
                        (d.cfg(target).get("data") or {}).keys()
                    )
                    if ref.get("key") not in keys:
                        ref_errors.append(
                            f"{w['displayName']}: env {env.get('name')}: key {ref.get('key')!r} missing in {ref.get('name')}"
                        )
    check(
        "workload ServiceAccount, ConfigMap, Secret and key references resolve in-namespace",
        not ref_errors,
        "; ".join(ref_errors),
    )

    # RBAC
    rbac_errors = []
    roles = {c["displayName"]: c for c in d.names("Role".split())}
    bindings = d.names("RoleBinding".split())
    for role in roles.values():
        if not (d.cfg(role).get("rules") or []):
            rbac_errors.append(f"{role['displayName']}: no rules")
    for rb in bindings:
        cfg = d.cfg(rb)
        ref = cfg.get("roleRef") or {}
        target = roles.get(ref.get("name"))
        if not target or d.ns(target) != d.ns(rb):
            rbac_errors.append(f"{rb['displayName']}: roleRef {ref.get('name')!r} missing in namespace")
        subjects = cfg.get("subjects") or []
        if not subjects:
            rbac_errors.append(f"{rb['displayName']}: no subjects")
        for subj in subjects:
            if subj.get("kind") == "ServiceAccount":
                sa = sas.get(subj.get("name"))
                if not sa or d.ns(sa) != subj.get("namespace"):
                    rbac_errors.append(f"{rb['displayName']}: subject {subj.get('name')!r} missing")
    check("RBAC Roles have rules and RoleBindings resolve to local Roles/ServiceAccounts", not rbac_errors, "; ".join(rbac_errors))

    # PDBs
    pdb_errors = []
    for pdb in d.names("PodDisruptionBudget".split()):
        spec = d.cfg(pdb).get("spec") or {}
        sel = {"matchLabels": (spec.get("selector") or {}).get("matchLabels") or {}}
        pods = d.matching_pods(d.ns(pdb), sel)
        if not pods:
            pdb_errors.append(f"{pdb['displayName']}: selector matches no pods")
        if "minAvailable" not in spec and "maxUnavailable" not in spec:
            pdb_errors.append(f"{pdb['displayName']}: no disruption budget value")
    check("PodDisruptionBudgets select workloads and set a budget", not pdb_errors, "; ".join(pdb_errors))

    # PriorityClass + usage
    pc_errors = []
    pcs = {c["displayName"]: c for c in d.names("PriorityClass".split())}
    for name, pc in pcs.items():
        cfg = d.cfg(pc)
        if not isinstance(cfg.get("value"), int) or cfg.get("value") <= 0:
            pc_errors.append(f"{name}: invalid value")
    for w in d.workloads():
        used = d.pod_spec(w).get("priorityClassName")
        if used and used not in pcs:
            pc_errors.append(f"{w['displayName']}: priorityClassName {used!r} missing")
    stateful = [w for w in d.workloads() if d.kind(w) == "StatefulSet"]
    if not all(d.pod_spec(w).get("priorityClassName") == "pc-ai-critical" for w in stateful):
        pc_errors.append("stateful workloads are not assigned pc-ai-critical")
    check("PriorityClass is valid and assigned to state workloads", not pc_errors, "; ".join(pc_errors))

    # Quota and LimitRange
    bounds_errors = []
    for q in d.names("ResourceQuota".split()):
        if not ((d.cfg(q).get("spec") or {}).get("hard") or {}):
            bounds_errors.append(f"{q['displayName']}: empty hard quota")
    for lr in d.names("LimitRange".split()):
        if not ((d.cfg(lr).get("spec") or {}).get("limits") or []):
            bounds_errors.append(f"{lr['displayName']}: no limits")
    check("ResourceQuota and LimitRange carry enforced values", not bounds_errors, "; ".join(bounds_errors))

    # Admission policy
    vap_errors = []
    vaps = {c["displayName"]: c for c in d.names("ValidatingAdmissionPolicy".split())}
    for name, vap in vaps.items():
        spec = d.cfg(vap).get("spec") or {}
        if not spec.get("validations"):
            vap_errors.append(f"{name}: no validations")
    governed = set()
    for rb in d.names("ValidatingAdmissionPolicyBinding".split()):
        spec = d.cfg(rb).get("spec") or {}
        policy = vaps.get(spec.get("policyName"))
        if not policy:
            vap_errors.append(f"{rb['displayName']}: policy {spec.get('policyName')!r} missing")
            continue
        mr = spec.get("matchResources") or {}
        ns_sel = mr.get("namespaceSelector")
        selected = {ns for ns in namespaces if evaluate_namespace_selector(d, ns, ns_sel)}
        governed |= selected
        expr = ((d.cfg(policy).get("spec") or {}).get("validations") or [{}])[0].get("expression", "")
        required_key = "app.kubernetes.io/part-of"
        required_val = "ai-native-platform"
        for w in d.workloads():
            if d.ns(w) in selected:
                have = labels_of(d.cfg(w).get("metadata"))
                if have.get(required_key) != required_val:
                    vap_errors.append(f"{w['displayName']}: lacks {required_key}={required_val}")
        if "part-of" not in expr:
            vap_errors.append(f"{policy['displayName']}: validation does not mention the required label")
    if governed != {"ns-ai-runtime", "ns-ai-state"}:
        vap_errors.append(f"governed namespaces are {sorted(governed)}, expected runtime and state")
    check(
        "ValidatingAdmissionPolicy enforces the workload label in runtime/state only",
        not vap_errors,
        "; ".join(vap_errors),
    )

    # Ingress
    ingress_errors = []
    for ing in d.names("Ingress".split()):
        for rule in (d.cfg(ing).get("spec") or {}).get("rules") or []:
            for path in (rule.get("http") or {}).get("paths") or []:
                backend = (path.get("backend") or {}).get("service") or {}
                svc = d.by_name.get(backend.get("name"))
                if not svc or d.kind(svc) != "Service" or d.ns(svc) != d.ns(ing):
                    ingress_errors.append(f"backend service {backend.get('name')!r} missing")
                    continue
                want = (backend.get("port") or {}).get("number")
                ports = (d.cfg(svc).get("spec") or {}).get("ports") or []
                if want is not None and not any(p.get("port") == want for p in ports):
                    ingress_errors.append(f"backend port {want} not present on {svc['displayName']}")
    check("Ingress backends resolve to in-namespace Services and ports", not ingress_errors, "; ".join(ingress_errors))

    # ServiceMonitor
    sm_errors = []
    for sm in d.names("ServiceMonitor".split()):
        spec = d.cfg(sm).get("spec") or {}
        ns_sel = spec.get("namespaceSelector") or {}
        names = ns_sel.get("matchNames") or list(namespaces)
        if ns_sel.get("any"):
            names = list(namespaces)
        sel = spec.get("selector") or {}
        targets = [
            s for s in services
            if d.ns(s) in names and d.labels_match(labels_of(d.cfg(s).get("metadata")), sel)
        ]
        if not targets:
            sm_errors.append(f"{sm['displayName']}: selector matches no Service")
        for ep in spec.get("endpoints") or []:
            port_name = ep.get("port")
            for svc in targets:
                ports = (d.cfg(svc).get("spec") or {}).get("ports") or []
                if not any(p.get("name") == port_name for p in ports):
                    sm_errors.append(f"{sm['displayName']}: endpoint port {port_name!r} not on {svc['displayName']}")
    check("ServiceMonitor selects a labelled Service with the named metrics port", not sm_errors, "; ".join(sm_errors))

    # NetworkPolicy traffic simulation
    np_errors = []
    state_ns = "ns-ai-state"
    np_by_name = {c["displayName"]: c for c in d.names("NetworkPolicy".split())}
    for required in ("netpol-default-deny", "netpol-ai-allowlist"):
        if required not in np_by_name:
            np_errors.append(f"{required} missing")
    if not np_errors:
        dns_labels = {"k8s-app": "kube-dns"}
        control_pod = {"app.kubernetes.io/name": "meshery-control", "app.kubernetes.io/part-of": "ai-native-platform"}
        obs_pod = {"app.kubernetes.io/name": "prometheus"}
        state_pg = {"app.kubernetes.io/name": "postgres", "app.kubernetes.io/part-of": "ai-native-platform"}
        state_redis = {"app.kubernetes.io/name": "redis", "app.kubernetes.io/part-of": "ai-native-platform"}
        scenarios = [
            ("control -> postgres:5432", "ns-ai-control", control_pod, state_ns, state_pg, 5432, "TCP", True),
            ("control -> redis:6379", "ns-ai-control", control_pod, state_ns, state_redis, 6379, "TCP", True),
            ("observability -> postgres:5432", "ns-ai-observability", obs_pod, state_ns, state_pg, 5432, "TCP", True),
            ("other namespace -> postgres:5432", "default", {"app": "intruder"}, state_ns, state_pg, 5432, "TCP", False),
            ("state -> kube-dns:53/udp", state_ns, state_pg, "kube-system", dns_labels, 53, "UDP", True),
            ("state -> control:8080", state_ns, state_pg, "ns-ai-control", control_pod, 8080, "TCP", False),
        ]
        for label, sns, sl, dns, dl, port, proto, expected in scenarios:
            actual = np_allows(d, sns, sl, dns, dl, port, proto)
            if actual != expected:
                np_errors.append(f"{label}: expected {'allow' if expected else 'deny'}, got {'allow' if actual else 'deny'}")
    check("NetworkPolicy simulation yields the expected state isolation flows", not np_errors, "; ".join(np_errors))

    # Annotation graph coverage
    connected = set()
    for rel in d.relationships:
        for selector in rel.get("selectors") or []:
            for side in ("from", "to"):
                for entry in (selector.get("allow") or {}).get(side) or []:
                    connected.add(entry.get("id"))
    orphans = [
        c["displayName"] for c in d.components
        if c["id"] not in connected and d.kind(c) != "Comment"
    ]
    check(
        "every component (except free-standing Comment notes) participates in the relationship graph",
        not orphans,
        ", ".join(orphans[:8]),
    )

    warnings = [
        "placeholder credentials are committed for local demonstration; replace them for production",
        "NetworkPolicy coverage is scoped to ns-ai-state; control/runtime/observability namespace policies are a follow-up",
        "annotation components (AI-native layers 1-5) are intent, not deployable workloads",
    ]

    stages = [
        ("namespaces", [c["displayName"] for c in d.names("Namespace".split())]),
        ("cluster policy", [c["displayName"] for c in d.names(["PriorityClass", "ValidatingAdmissionPolicy", "ValidatingAdmissionPolicyBinding"])]),
        ("identity/config/storage", [c["displayName"] for c in d.names(["ServiceAccount", "Role", "RoleBinding", "ConfigMap", "Secret", "PersistentVolumeClaim", "ResourceQuota", "LimitRange"])]),
        ("services/network policy", [c["displayName"] for c in d.names(["Service", "NetworkPolicy", "PodDisruptionBudget", "Ingress"])]),
        ("workloads", [c["displayName"] for c in d.workloads()]),
        ("operators/observability CRDs", [c["displayName"] for c in d.names(["MeshSync", "Broker", "Prometheus", "Alertmanager", "ServiceMonitor", "PrometheusRule"])]),
    ]

    return {
        "components": len(d.components),
        "native": len(d.native),
        "annotations": len(d.annotations),
        "relationships": len(d.relationships),
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "deploy_plan": stages,
    }


def main():
    parser = argparse.ArgumentParser(description="Offline design simulation")
    parser.add_argument("design", nargs="?", default="generated/design.yml")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args()

    result = run(Design(args.design))

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        passed = sum(1 for c in result["checks"] if c["ok"])
        total = len(result["checks"])
        print("AI-Native Platform - Offline Deployment Simulation")
        print(f"components: {result['components']} ({result['native']} native, {result['annotations']} annotation)")
        print(f"relationships: {result['relationships']}")
        print()
        for check in result["checks"]:
            status = "PASS" if check["ok"] else "FAIL"
            suffix = f"  -- {check['detail']}" if check["detail"] else ""
            print(f"{status} {check['name']}{suffix}")
        print()
        print("deploy order (recommended):")
        for i, (stage, names) in enumerate(result["deploy_plan"], 1):
            print(f"  {i}. {stage}: {len(names)}")
        print()
        print("warnings:")
        for warning in result["warnings"]:
            print(f"  - {warning}")
        print()
        print(f"SUMMARY: {passed}/{total} checks passed, {len(result['errors'])} failed")

    sys.exit(1 if result["errors"] else 0)


if __name__ == "__main__":
    main()
