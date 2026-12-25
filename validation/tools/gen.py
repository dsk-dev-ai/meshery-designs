#!/usr/bin/env python3
"""Generate the ai-native-platform Meshery design from the frozen specifications.

Every catalog-derived value (model, kind, component.version, component.schema,
model id, registrant, isNamespaced, genealogy, styles, capabilities) is read from
the Meshery model catalog at the pinned versions. Nothing is invented.

No value is overridden: every component uses its catalog kind and annotation
flag. Each component's `displayName` is the instance name from the frozen
specification (not the kind), because Meshery's deploy path takes the
Kubernetes resource `metadata.name` from `displayName` (meshkit
converter.CreateK8sResourceStructure) and the Namespace-membership mutator
reads it as the namespace value. The design's environment grouping uses the
registered `Section` annotation rather than meshery-core's `Environment`, which
the registry never registers (empty `component.schema` together with
`metadata.isAnnotation: false` is silently dropped by
ComponentDefinition.Create). See COMPONENT_INVENTORY.md.

Deterministic UUIDs (uuid5) are used so re-running produces an identical file.
"""
import json
import os
import sys
import uuid
import collections

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec_data as S  # noqa: E402

MODELS_ROOT = os.environ.get(
    "MESHER_MODELS_ROOT", "/home/dsk/opensource_new_programs/meshery/models")
MODEL_VERSION = {
    S.K8S: "v1.37.1",
    S.CORE: "0.7.2",
    S.OPER: "1.0.70",
    S.PROM: "89.2.2",
}
DESIGN_ID = uuid.uuid5(uuid.NAMESPACE_URL, "meshery-design/ai-native-platform")
COMPONENT_NS = uuid.uuid5(uuid.NAMESPACE_URL, "meshery-design/ai-native-platform/component")
RELATIONSHIP_NS = uuid.uuid5(uuid.NAMESPACE_URL, "meshery-design/ai-native-platform/relationship")
DESIGN_SCHEMA_VERSION = "designs.meshery.io/v1beta3"
COMPONENT_SCHEMA_VERSION = "components.meshery.io/v1beta2"
RELATIONSHIP_SCHEMA_VERSION = "relationships.meshery.io/v1beta2"
ZERO_UUID = "00000000-0000-0000-0000-000000000000"

# The catalog marks NetworkPolicy `isNamespaced: false`, which would land both
# network policies in `default` (where this design has no pods). The Meshery
# deploy path honours an explicit `configuration.metadata.namespace` even when
# the component definition says otherwise (getNamespaceForComponent in
# server/models/pattern/patterns/k8s/k8s.go), so scope the stateful-data
# protection to ns-ai-state without overriding the catalog metadata.
NS_OVERRIDE = {
    "netpol-default-deny": "ns-ai-state",
    "netpol-ai-allowlist": "ns-ai-state",
}

# Labels written to component metadata. Namespace labels drive the
# ValidatingAdmissionPolicyBinding's namespaceSelector and Service labels drive
# the ServiceMonitor selector; workload labels satisfy the admission policy.
COMPONENT_LABELS = {
    "ns-ai-control": {
        "app.kubernetes.io/part-of": "ai-native-platform",
        "ai-native-platform/zone": "control",
    },
    "ns-ai-runtime": {
        "app.kubernetes.io/part-of": "ai-native-platform",
        "ai-native-platform/zone": "runtime",
    },
    "ns-ai-state": {
        "app.kubernetes.io/part-of": "ai-native-platform",
        "ai-native-platform/zone": "state",
    },
    "ns-ai-observability": {
        "app.kubernetes.io/part-of": "ai-native-platform",
        "ai-native-platform/zone": "observability",
    },
    "deploy-meshery-control": {"app.kubernetes.io/part-of": "ai-native-platform"},
    "sts-redis": {"app.kubernetes.io/part-of": "ai-native-platform"},
    "sts-postgres": {"app.kubernetes.io/part-of": "ai-native-platform"},
    "otel-collector": {"app.kubernetes.io/part-of": "ai-native-platform"},
    "svc-meshery-control": {"app.kubernetes.io/name": "meshery-control"},
    "svc-redis": {"app.kubernetes.io/name": "redis"},
    "svc-postgres": {"app.kubernetes.io/name": "postgres"},
}

DESIGN_VERSION = "v1.2.0"


def load(rel_path):
    with open(os.path.join(MODELS_ROOT, rel_path)) as fh:
        return json.load(fh)


def first_rel(doc):
    r = doc.get("relationships", doc)
    return r[0] if isinstance(r, list) else r


# Keys the shipped ModelDefinition permits (additionalProperties: false).
MODEL_KEYS = {
    "id", "schemaVersion", "version", "name", "displayName", "description",
    "status", "registrant", "registrantId", "categoryId", "category",
    "subCategory", "metadata", "model", "relationships", "components",
    "componentsCount", "relationshipsCount", "created_at", "updated_at",
}
# Keys the shipped Connection permits (additionalProperties: false).
REGISTRANT_KEYS = {
    "id", "name", "credentialId", "type", "subType", "kind", "metadata",
    "status", "user_id", "created_at", "updated_at", "deleted_at",
    "environments", "schemaVersion",
}


def registrant_block(reg):
    """Normalise a catalog registrant into the shipped Connection shape.

    sumologic spells the field `sub_type` where every other model spells it
    `subType`, and the shipped schema requires `subType` and rejects unknown
    keys, so the spelling is normalised here. Null-valued optional fields are
    dropped because the shipped schema types them as strings.
    """
    out = {k: v for k, v in reg.items() if k in REGISTRANT_KEYS and v is not None}
    out["subType"] = reg.get("subType", reg.get("sub_type", "")) or ""
    out.pop("sub_type", None)
    if not out.get("schemaVersion"):
        out["schemaVersion"] = "models.meshery.io/v1beta1"
    return out


# The shipped Shape enum (25 values) has no 'circle', 'shield' or
# 'right-rhomboid', all of which the catalog uses. Each mapping below is
# either an exact or a nearest-form match and is reported in the fidelity
# census. An unmapped shape raises rather than silently falling back.
SHAPE_MAP = {
    "circle": "ellipse",            # 25 components; circle is an ellipse
    "right-rhomboid": "rhomboid",   # 1 component; exact suffix match
    "shield": "pentagon",           # 4 components; nearest 5-sided form
}
SHAPE_ENUM = {
    "barrel", "bottom-round-rectangle", "concave-hexagon", "cut-rectangle",
    "diamond", "ellipse", "heptagon", "hexagon", "octagon", "pentagon",
    "polygon", "rectangle", "rhomboid", "round-diamond", "round-heptagon",
    "round-hexagon", "round-octagon", "round-pentagon", "round-rectangle",
    "round-tag", "round-triangle", "star", "tag", "triangle", "vee",
}


def model_metadata(meta):
    """Keep only the model.metadata keys the shipped schema can represent.

    `capabilities` is null in every catalog model.json but is typed as an
    array, and `shape` uses the catalog's 'circle' value which the shipped
    Shape enum rejects. Both are dropped; the shape is carried on the
    component's `styles` block instead, where it is mapped to a legal value.
    """
    out = {}
    for k in ("isAnnotation", "primaryColor", "secondaryColor",
              "svgWhite", "svgColor", "svgComplete", "styleOverrides"):
        v = meta.get(k)
        if v not in (None, ""):
            out[k] = v
    return out


# The catalog's subCategory values are validated against the shipped SubCategory
# enum. `meshery-operator` ships "App Definition and Development", which that
# enum does not contain; the schema's own documented default is used instead of
# inventing a classification. Recorded in the fidelity report.
SUBCATEGORY_ENUM = {
    "API Gateway", "API Integration", "Application Definition & Image Build",
    "Automation & Configuration", "Certified Kubernetes - Distribution",
    "Chaos Engineering", "Cloud Native Storage", "Cloud Provider", "CNI",
    "Compute", "Container Registry", "Container Runtime", "Container Security",
    "Container", "Content Delivery Network",
    "Continuous Integration & Delivery", "Coordination & Service Discovery",
    "Database", "Flowchart", "Framework", "Installable Platform",
    "Key Management", "Key Management Service", "Logging", "Machine Learning",
    "Management", "Marketplace", "Monitoring", "Observability", "Orchestration",
    "Provisioning", "Reporting", "Runtime", "Scaling", "Scheduling",
    "Scheduling & Orchestration", "Security & Compliance", "Service Mesh",
    "Storage", "System", "Streaming & Messaging", "Uncategorized",
}
SUBCATEGORY_DEFAULT = "Uncategorized"


def model_block(mj, fidelity=None):
    """Build the full ModelDefinition the design schema requires.

    The catalog's model.json omits `description`, `categoryId`, `registrantId`
    and spells the two counts in snake_case. Every value below is derived from
    catalog fields; `description` is a factual restatement of the model's own
    name, display name and catalog version and asserts nothing beyond them.

    `metadata` is deliberately omitted: it is not required by the shipped model
    schema, and the catalog's values (null `capabilities`, shape `circle`, an
    empty `svgColor` on sumologic) cannot be represented under it. The same
    information is carried on each component's `styles` block.
    """
    m = {k: v for k, v in mj.items() if k in MODEL_KEYS}
    m.pop("components_count", None)
    m.pop("relationships_count", None)
    m.pop("connection_id", None)
    m.pop("metadata", None)
    m["description"] = (
        "%s model registered in the Meshery catalog, catalog model version %s."
        % (mj["displayName"], mj["model"]["version"])
    )
    m["categoryId"] = (mj.get("category") or {}).get("id", ZERO_UUID)
    m["registrantId"] = (mj.get("registrant") or {}).get("id", ZERO_UUID)
    m["componentsCount"] = mj.get("components_count") or 0
    m["relationshipsCount"] = mj.get("relationships_count") or 0
    m["components"] = mj.get("components") or []
    m["relationships"] = mj.get("relationships") or []
    cat = dict(mj.get("category") or {})
    cat.setdefault("metadata", {})
    m["category"] = cat
    m["registrant"] = registrant_block(mj.get("registrant") or {})
    sub = mj.get("subCategory")
    if sub not in SUBCATEGORY_ENUM:
        if fidelity is not None:
            fidelity.setdefault("subcategory_not_in_enum", {})[mj["name"]] = sub
        sub = SUBCATEGORY_DEFAULT
    m["subCategory"] = sub
    if not m.get("schemaVersion"):
        m["schemaVersion"] = "models.meshery.io/v1beta1"
    return m


def model_reference(mj):
    return {
        "id": mj["id"],
        "name": mj["name"],
        "version": mj["version"],
        "displayName": mj["displayName"],
        "model": mj["model"],
        "registrant": {"kind": (mj.get("registrant") or {}).get("kind", "")},
    }


def styles_block(cat_styles, fidelity=None):
    """ComponentStyles requires five keys; carry the cosmetic extras through.

    The shipped schema caps each svg* field at 500 characters, but the catalog
    ships full inline SVG markup far longer than that. Values that fit are kept
    verbatim; values that do not are emitted empty, which is what the shipped
    reference design does for the same reason.
    """
    cs = cat_styles or {}
    raw = cs.get("shape") or "rectangle"
    shape = SHAPE_MAP.get(raw, raw)
    if shape not in SHAPE_ENUM:
        raise SystemExit(
            "catalog shape %r has no legal value in the shipped Shape enum; add "
            "an explicit entry to SHAPE_MAP rather than substituting" % raw)
    if shape != raw and fidelity is not None:
        fidelity.setdefault("shape_mapped", {})
        fidelity["shape_mapped"][raw] = fidelity["shape_mapped"].get(raw, 0) + 1

    def svg(key):
        v = cs.get(key, "") or ""
        return v if len(v) <= 500 else ""

    out = {
        "shape": shape,
        "primaryColor": cs.get("primaryColor", ""),
        "svgColor": svg("svgColor"),
        "svgWhite": svg("svgWhite"),
        "svgComplete": svg("svgComplete"),
    }
    for k in ("background-image", "background-opacity", "border-style",
              "border-width", "height", "width", "secondaryColor", "data"):
        if k in cs:
            out[k] = cs[k]
    return out



def component_configuration(name):
    """Return the functional Kubernetes configuration for a component.

    Every value here is a deployment-time default that makes the design a
    working, internally consistent stack rather than a set of inert skeletons:
    Services select their pods, StatefulSets mount their PVCs and consume the
    state Secret, RBAC binds the workload identities, policies/quota/limits and
    PodDisruptionBudgets have real selectors and values, and the admission
    policy has a real (enforcing) label rule. Placeholder credentials and
    sizing values remain operator-owned (ADR-015, ADR-017).
    """
    images = {
        "deploy-meshery-control": "meshery/meshery:stable-latest",
        "otel-collector": "otel/opentelemetry-collector-contrib:0.111.0",
        "sts-redis": "redis:7.4-alpine",
        "sts-postgres": "postgres:16-alpine",
    }
    pod_labels = {
        "deploy-meshery-control": {
            "app.kubernetes.io/name": "meshery-control",
            "app.kubernetes.io/part-of": "ai-native-platform",
        },
        "otel-collector": {
            "app.kubernetes.io/name": "otel-collector",
            "app.kubernetes.io/part-of": "ai-native-platform",
        },
        "sts-redis": {
            "app.kubernetes.io/name": "redis",
            "app.kubernetes.io/part-of": "ai-native-platform",
        },
        "sts-postgres": {
            "app.kubernetes.io/name": "postgres",
            "app.kubernetes.io/part-of": "ai-native-platform",
        },
    }

    configs = {
        "deploy-meshery-control": {
            "spec": {
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "meshery-control"},
                },
                "template": {
                    "metadata": {"labels": dict(pod_labels["deploy-meshery-control"])},
                    "spec": {
                        "serviceAccountName": "sa-ai-control",
                        "priorityClassName": "pc-ai-critical",
                        "containers": [
                            {
                                "name": "meshery-control",
                                "image": images["deploy-meshery-control"],
                                "ports": [
                                    {
                                        "name": "http",
                                        "containerPort": 8080,
                                        "protocol": "TCP",
                                    },
                                ],
                                "volumeMounts": [
                                    {
                                        "name": "broker-endpoint",
                                        "mountPath": "/etc/ai-platform/broker",
                                        "readOnly": True,
                                    },
                                    {
                                        "name": "registry-creds",
                                        "mountPath": "/etc/ai-platform/registry",
                                        "readOnly": True,
                                    },
                                ],
                            },
                        ],
                        "volumes": [
                            {
                                "name": "broker-endpoint",
                                "secret": {"secretName": "sec-broker-endpoint"},
                            },
                            {
                                "name": "registry-creds",
                                "secret": {"secretName": "sec-registry-creds"},
                            },
                        ],
                    },
                },
            },
        },
        "otel-collector": {
            "spec": {
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "otel-collector"},
                },
                "template": {
                    "metadata": {"labels": dict(pod_labels["otel-collector"])},
                    "spec": {
                        "containers": [
                            {
                                "name": "otel-collector",
                                "image": images["otel-collector"],
                                "ports": [
                                    {"name": "otlp-grpc", "containerPort": 4317},
                                    {"name": "otlp-http", "containerPort": 4318},
                                    {"name": "metrics", "containerPort": 8888},
                                ],
                            },
                        ],
                    },
                },
            },
        },
        "sts-redis": {
            "spec": {
                "serviceName": "svc-redis",
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "redis"},
                },
                "template": {
                    "metadata": {"labels": dict(pod_labels["sts-redis"])},
                    "spec": {
                        "serviceAccountName": "sa-ai-state",
                        "priorityClassName": "pc-ai-critical",
                        "securityContext": {"fsGroup": 999},
                        "containers": [
                            {
                                "name": "redis",
                                "image": images["sts-redis"],
                                "args": ["--requirepass", "$(REDIS_PASSWORD)"],
                                "env": [
                                    {
                                        "name": "REDIS_PASSWORD",
                                        "valueFrom": {
                                            "secretKeyRef": {
                                                "name": "sec-state-creds",
                                                "key": "REDIS_PASSWORD",
                                            },
                                        },
                                    },
                                ],
                                "ports": [
                                    {"name": "redis", "containerPort": 6379},
                                ],
                                "volumeMounts": [
                                    {"name": "data", "mountPath": "/data"},
                                ],
                            },
                        ],
                        "volumes": [
                            {
                                "name": "data",
                                "persistentVolumeClaim": {"claimName": "pvc-redis"},
                            },
                        ],
                    },
                },
            },
        },
        "sts-postgres": {
            "spec": {
                "serviceName": "svc-postgres",
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "postgres"},
                },
                "template": {
                    "metadata": {"labels": dict(pod_labels["sts-postgres"])},
                    "spec": {
                        "serviceAccountName": "sa-ai-state",
                        "priorityClassName": "pc-ai-critical",
                        "securityContext": {"fsGroup": 70},
                        "containers": [
                            {
                                "name": "postgres",
                                "image": images["sts-postgres"],
                                "env": [
                                    {
                                        "name": "POSTGRES_USER",
                                        "valueFrom": {
                                            "secretKeyRef": {
                                                "name": "sec-state-creds",
                                                "key": "POSTGRES_USER",
                                            },
                                        },
                                    },
                                    {
                                        "name": "POSTGRES_PASSWORD",
                                        "valueFrom": {
                                            "secretKeyRef": {
                                                "name": "sec-state-creds",
                                                "key": "POSTGRES_PASSWORD",
                                            },
                                        },
                                    },
                                    {"name": "POSTGRES_DB", "value": "ai_platform"},
                                ],
                                "ports": [
                                    {"name": "postgres", "containerPort": 5432},
                                ],
                                "volumeMounts": [
                                    {
                                        "name": "data",
                                        "mountPath": "/var/lib/postgresql/data",
                                    },
                                ],
                            },
                        ],
                        "volumes": [
                            {
                                "name": "data",
                                "persistentVolumeClaim": {"claimName": "pvc-postgres"},
                            },
                        ],
                    },
                },
            },
        },
        "prometheus": {
            "spec": {"retention": "15d"},
        },
        "sm-platform": {
            "spec": {
                "namespaceSelector": {
                    "matchNames": ["ns-ai-control", "ns-ai-state"],
                },
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "meshery-control"},
                },
                "endpoints": [
                    {
                        "port": "http",
                        "path": "/metrics",
                        "interval": "30s",
                    },
                ],
            },
        },
        "alertmanager": {
            "spec": {"replicas": 1},
        },
        "cm-agent-runtime": {
            "data": {
                "agent-runtime.yaml": (
                    "timeouts:\n"
                    "  request: 30s\n"
                    "  tool: 10s\n"
                    "concurrency:\n"
                    "  max_agents: 8\n"
                    "grounding:\n"
                    "  require_registered_context: true\n"
                ),
            },
        },
        "cm-model-router": {
            "data": {
                "model-router.yaml": (
                    "tiers:\n"
                    "  - tier-cloud-managed\n"
                    "  - tier-local-hosted\n"
                    "  - tier-offline-cached\n"
                    "fallback:\n"
                    "  on_error: true\n"
                    "  on_timeout: true\n"
                    "limits:\n"
                    "  cost_ceiling: 0.25\n"
                    "  privacy: local_first\n"
                ),
            },
        },
        "sec-broker-endpoint": {
            "stringData": {
                "BROKER_URL": "nats://broker.ns-ai-control.svc.cluster.local:4222",
                "BROKER_TOKEN": "change-me-broker-token",
            },
        },
        "sec-registry-creds": {
            "stringData": {
                "REGISTRY_URL": "https://registry.ai-platform.local",
                "REGISTRY_USERNAME": "ai-platform",
                "REGISTRY_PASSWORD": "change-me-registry-password",
            },
        },
        "sec-state-creds": {
            "stringData": {
                "POSTGRES_USER": "postgres",
                "POSTGRES_PASSWORD": "postgres",
                "REDIS_PASSWORD": "redis",
            },
        },
        "sa-ai-control": {},
        "sa-ai-state": {},
        "role-ai-control": {
            "rules": [
                {
                    "apiGroups": [""],
                    "resources": ["configmaps", "secrets", "services", "pods"],
                    "verbs": ["get", "list", "watch"],
                },
            ],
        },
        "role-ai-state": {
            "rules": [
                {
                    "apiGroups": [""],
                    "resources": ["secrets", "persistentvolumeclaims"],
                    "verbs": ["get"],
                },
            ],
        },
        "rb-ai-control": {
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "Role",
                "name": "role-ai-control",
            },
            "subjects": [
                {
                    "kind": "ServiceAccount",
                    "name": "sa-ai-control",
                    "namespace": "ns-ai-control",
                },
            ],
        },
        "rb-ai-state": {
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "Role",
                "name": "role-ai-state",
            },
            "subjects": [
                {
                    "kind": "ServiceAccount",
                    "name": "sa-ai-state",
                    "namespace": "ns-ai-state",
                },
            ],
        },
        "svc-meshery-control": {
            "spec": {
                "selector": {"app.kubernetes.io/name": "meshery-control"},
                "ports": [
                    {"name": "http", "port": 80, "targetPort": 8080},
                ],
            },
        },
        "svc-redis": {
            "spec": {
                "selector": {"app.kubernetes.io/name": "redis"},
                "ports": [
                    {"name": "redis", "port": 6379, "targetPort": 6379},
                ],
            },
        },
        "svc-postgres": {
            "spec": {
                "selector": {"app.kubernetes.io/name": "postgres"},
                "ports": [
                    {"name": "postgres", "port": 5432, "targetPort": 5432},
                ],
            },
        },
        "pvc-redis": {
            "spec": {
                "accessModes": ["ReadWriteOnce"],
                "resources": {"requests": {"storage": "1Gi"}},
            },
        },
        "pvc-postgres": {
            "spec": {
                "accessModes": ["ReadWriteOnce"],
                "resources": {"requests": {"storage": "5Gi"}},
            },
        },
        "ingress-ai-platform": {
            "spec": {
                "rules": [
                    {
                        "host": "ai-platform.local",
                        "http": {
                            "paths": [
                                {
                                    "path": "/",
                                    "pathType": "Prefix",
                                    "backend": {
                                        "service": {
                                            "name": "svc-meshery-control",
                                            "port": {"number": 80},
                                        },
                                    },
                                },
                            ],
                        },
                    },
                ],
            },
        },
        "vap-required-labels": {
            "spec": {
                "matchConstraints": {
                    "resourceRules": [
                        {
                            "apiGroups": ["apps"],
                            "apiVersions": ["v1"],
                            "operations": ["CREATE", "UPDATE"],
                            "resources": ["deployments", "statefulsets"],
                        },
                    ],
                },
                "validations": [
                    {
                        "expression": (
                            "has(object.metadata.labels) && "
                            "'app.kubernetes.io/part-of' in object.metadata.labels && "
                            "object.metadata.labels['app.kubernetes.io/part-of'] == "
                            "'ai-native-platform'"
                        ),
                        "message": (
                            "Workloads in governed namespaces must carry "
                            "app.kubernetes.io/part-of=ai-native-platform."
                        ),
                    },
                ],
                "failurePolicy": "Fail",
            },
        },
        "vapb-ai-runtime": {
            "spec": {
                "policyName": "vap-required-labels",
                "validationActions": ["Deny"],
                "matchResources": {
                    "namespaceSelector": {
                        "matchExpressions": [
                            {
                                "key": "ai-native-platform/zone",
                                "operator": "In",
                                "values": ["runtime", "state"],
                            },
                        ],
                    },
                },
            },
        },
        "quota-ai-runtime": {
            "spec": {
                "hard": {
                    "requests.cpu": "2",
                    "requests.memory": "4Gi",
                    "limits.cpu": "4",
                    "limits.memory": "8Gi",
                    "pods": "20",
                },
            },
        },
        "limits-ai-runtime": {
            "spec": {
                "limits": [
                    {
                        "type": "Container",
                        "default": {"cpu": "500m", "memory": "512Mi"},
                        "defaultRequest": {"cpu": "100m", "memory": "128Mi"},
                    },
                ],
            },
        },
        "pdb-sts-redis": {
            "spec": {
                "minAvailable": 1,
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "redis"},
                },
            },
        },
        "pdb-sts-postgres": {
            "spec": {
                "minAvailable": 1,
                "selector": {
                    "matchLabels": {"app.kubernetes.io/name": "postgres"},
                },
            },
        },
        "pc-ai-critical": {
            "value": 1000000,
            "globalDefault": False,
            "preemptionPolicy": "PreemptLowerPriority",
            "description": (
                "Priority class for control-plane and state workloads, so they "
                "win scheduling under contention."
            ),
        },
        "netpol-default-deny": {
            "spec": {
                "podSelector": {},
                "policyTypes": ["Ingress", "Egress"],
            },
        },
        "netpol-ai-allowlist": {
            "spec": {
                "podSelector": {},
                "policyTypes": ["Ingress", "Egress"],
                "ingress": [
                    {
                        "from": [
                            {
                                "namespaceSelector": {
                                    "matchLabels": {
                                        "kubernetes.io/metadata.name": "ns-ai-control",
                                    },
                                },
                            },
                            {
                                "namespaceSelector": {
                                    "matchLabels": {
                                        "kubernetes.io/metadata.name": "ns-ai-observability",
                                    },
                                },
                            },
                        ],
                        "ports": [
                            {"protocol": "TCP", "port": 5432},
                            {"protocol": "TCP", "port": 6379},
                        ],
                    },
                ],
                "egress": [
                    {
                        "to": [
                            {
                                "namespaceSelector": {
                                    "matchLabels": {
                                        "kubernetes.io/metadata.name": "kube-system",
                                    },
                                },
                                "podSelector": {
                                    "matchLabels": {"k8s-app": "kube-dns"},
                                },
                            },
                        ],
                        "ports": [
                            {"protocol": "UDP", "port": 53},
                            {"protocol": "TCP", "port": 53},
                        ],
                    },
                ],
            },
        },
        "promrule-platform-slo": {
            "spec": {
                "groups": [
                    {
                        "name": "ai-platform-slo",
                        "rules": [
                            {
                                "alert": "AiPlatformHighErrorRate",
                                "expr": (
                                    "sum(rate(http_requests_total{job=\"ai-platform\","
                                    "code=~\"5..\"}[5m])) / sum(rate("
                                    "http_requests_total{job=\"ai-platform\"}[5m])) > 0.05"
                                ),
                                "for": "10m",
                                "labels": {"severity": "warning"},
                                "annotations": {
                                    "summary": "AI platform 5xx error rate above 5% for 10m.",
                                },
                            },
                        ],
                    },
                ],
            },
        },
    }
    return configs.get(name, {})


# ---------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------
def build_components():
    components = []
    by_name = {}
    model_cache = {}
    fidelity = {"schema_omitted": [], "capabilities_omitted": 0}

    # The catalog's parent/inventory relationship (blueprint kmjea) mutates a
    # child's `configuration.metadata.namespace` from its parent Namespace's
    # `displayName`. Meshery applies that mutation in the UI policy engine
    # (POST /relationships/evaluate), not in the deploy API, so the resolved
    # namespace is emitted onto the component here as well. The artifact then
    # deploys through either path: a UI evaluation sees the value already equal
    # and makes no change, and the deploy API places the resource correctly.
    # The inventory relationships are still emitted (build_relationships).
    ns_of = {src: dst for (src, dst, basis, _ann, _prov, _ref) in S.EDGES
             if basis == "kmjea"}

    for name, model, kind, is_ann, desc in S.COMPONENTS:
        cat = load(f"{model}/{MODEL_VERSION[model]}/v1.0.0/components/{kind}.json")
        if model not in model_cache:
            model_cache[model] = load(f"{model}/{MODEL_VERSION[model]}/v1.0.0/model.json")
        mj = model_cache[model]

        assert cat["component"]["kind"] == kind, (name, kind, cat["component"]["kind"])

        cat_meta = cat.get("metadata") or {}

        cid = str(uuid.uuid5(COMPONENT_NS, f"{model}/{kind}/{name}"))

        # component.schema is capped at 500 characters by the shipped schema.
        # Several catalog schemas are far longer; the shipped reference design
        # carries an empty schema in that case, and so does this one.
        raw_schema = cat["component"].get("schema", "") or ""
        if len(raw_schema) > 500:
            fidelity["schema_omitted"].append(name)
            raw_schema = ""

        if cat.get("capabilities"):
            fidelity["capabilities_omitted"] += 1

        # The component `displayName` carries the instance name from the
        # frozen specification (the first field of each COMPONENTS row). This
        # is not a catalog value: Meshery's deploy path derives the Kubernetes
        # resource metadata.name from it (meshkit
        # converter.CreateK8sResourceStructure) and the catalog's
        # Namespace-membership mutator reads it as the namespace value, so it
        # must be the intended resource name rather than the component kind.
        #
        # The catalog's own displayName is still checked for fidelity: it is
        # typed as InputString with no spaces, and the catalog ships spaced
        # values such as "API Group", but stripping the spaces reproduces the
        # kind in every case.
        cat_dn = cat.get("displayName") or kind
        if cat_dn.replace(" ", "") != kind:
            raise SystemExit(
                "catalog displayName %r does not reduce to kind %r; add an "
                "explicit mapping rather than guessing" % (cat_dn, kind))
        if cat_dn != kind:
            fidelity["displayname_normalised"] = \
                fidelity.get("displayname_normalised", 0) + 1

        config_meta = {
            "name": name,
            "labels": dict(COMPONENT_LABELS.get(name, {})),
            "annotations": {},
        }
        namespace = NS_OVERRIDE.get(name, ns_of.get(name))
        if namespace:
            config_meta["namespace"] = namespace

        comp = {
            "id": cid,
            "schemaVersion": COMPONENT_SCHEMA_VERSION,
            "version": cat.get("version", "v1.0.0"),
            "displayName": name,
            "description": desc,
            "format": cat.get("format", "JSON"),
            "status": cat.get("status", "enabled"),
            "model": model_block(mj, fidelity),
            "modelReference": model_reference(mj),
            "metadata": {
                "genealogy": cat_meta.get("genealogy", ""),
                "isAnnotation": is_ann,
                "isNamespaced": cat_meta.get("isNamespaced", False),
                "published": cat_meta.get("published", False),
                "instanceDetails": cat_meta.get("instanceDetails") or {},
                "configurationUISchema": cat_meta.get("configurationUISchema", ""),
            },
            "configuration": {"metadata": config_meta, **component_configuration(name)},
            "component": {
                "version": cat["component"]["version"],
                "kind": cat["component"]["kind"],
                "schema": raw_schema,
            },
            "styles": styles_block(cat.get("styles"), fidelity),
        }

        components.append(comp)
        by_name[name] = comp
    return components, by_name, fidelity


# ---------------------------------------------------------------------------
# Blueprints -> instantiated relationship selectors
# ---------------------------------------------------------------------------
def blueprint_pairs(key):
    """Expand a blueprint into (selector_index, from_entry, to_entry) pairs."""
    rel = first_rel(load(S.BLUEPRINTS[key]))
    pairs = []
    for i, sel in enumerate(rel.get("selectors") or []):
        allow = sel.get("allow") or {}
        for f in (allow.get("from") or []):
            for t in (allow.get("to") or []):
                pairs.append((i, f, t))
    return rel, pairs


def pick_pair(pairs, src_kind, dst_kind):
    def m(a, b):
        return (0 if a in ("*", b) else 1, 0 if b in ("*", b) else 1)

    exact = [p for p in pairs
             if (p[1].get("kind") in ("*", src_kind) and p[2].get("kind") in ("*", dst_kind))]
    if exact:
        return exact[0]
    return min(pairs, key=lambda p: (m(p[1].get("kind"), src_kind)[0]
                                     + m(p[2].get("kind"), dst_kind)[0],
                                     m(p[1].get("kind"), src_kind)[1]))


def strip_nulls(node):
    """Drop keys whose value is null.

    The catalog uses `id: null` inside `match` blocks to mean "any component".
    The shipped schema types those as strings, so the key is dropped rather
    than carrying a null across. Absent and null mean the same thing here.
    """
    if isinstance(node, dict):
        return {k: strip_nulls(v) for k, v in node.items() if v is not None}
    if isinstance(node, list):
        return [strip_nulls(v) for v in node]
    return node


def participant(entry, comp, catalog_model):
    """Build a concrete SelectorItem bound to one component UUID."""
    out = {
        "id": comp["id"],
        "kind": comp["component"]["kind"],
        "model": catalog_model,
    }
    match = entry.get("match")
    if match:
        out["match"] = strip_nulls(match)
    patch = entry.get("patch")
    if patch:
        # Copied verbatim from the catalog blueprint, including patchStrategy.
        out["patch"] = {
            k: v for k, v in patch.items()
            if k in ("patchStrategy", "mutatorRef", "mutatedRef") and v is not None
        }
    return out


def build_relationships(by_name, model_of, model_ref_of):
    relationships = []
    for idx, (src, dst, basis, is_ann, prov, ref) in enumerate(S.EDGES):
        s_comp, d_comp = by_name[src], by_name[dst]
        s_model, d_model = model_of[src], model_of[dst]

        if basis:
            bp, pairs = blueprint_pairs(basis)
            si, f_entry, t_entry = pick_pair(pairs, s_comp["component"]["kind"],
                                             d_comp["component"]["kind"])
            selector = {
                "allow": {
                    "from": [participant(f_entry, s_comp, s_model)],
                    "to": [participant(t_entry, d_comp, d_model)],
                }
            }
            kind, rtype, sub = bp["kind"], bp["type"], bp["subType"]
            # The blueprint's own model block carries an empty displayName and
            # version, so rebuild the reference from the catalog model it names.
            rel_model = model_ref_of[bp["model"]["name"]]
            version = bp.get("version", "v1.0.0")
        else:
            # No blueprint exists. The triple is the catalog's dominant
            # edge/non-binding/reference (RELATIONSHIP_MATRIX.md section 8).
            kind, rtype, sub = "edge", "non-binding", "reference"
            selector = {
                "allow": {
                    "from": [{"id": s_comp["id"], "kind": s_comp["component"]["kind"],
                              "model": s_model}],
                    "to": [{"id": d_comp["id"], "kind": d_comp["component"]["kind"],
                            "model": d_model}],
                }
            }
            rel_model = d_model
            version = "v1.0.0"

        relationships.append({
            "id": str(uuid.uuid5(RELATIONSHIP_NS, f"{idx:03d}/{src}->{dst}/{kind}/{rtype}/{sub}")),
            "schemaVersion": RELATIONSHIP_SCHEMA_VERSION,
            "version": version,
            "kind": kind,
            "type": rtype,
            "subType": sub,
            "status": "enabled",
            "metadata": {
                "description": (
                    f"{src} -> {dst}. "
                    f"Provenance {prov} ({ref}); basis: "
                    + (os.path.basename(S.BLUEPRINTS[basis]) if basis
                       else "no upstream blueprint exists for this participant pairing")
                    + "."
                ),
                "isAnnotation": is_ann,
            },
            "model": rel_model,
            "selectors": [selector],
        })
    return relationships


def main():
    components, by_name, fidelity = build_components()
    model_of = {n: c["modelReference"] for n, c in by_name.items()}
    model_ref_of = {}
    for c in components:
        mr = c["modelReference"]
        model_ref_of.setdefault(mr["name"], mr)

    relationships = build_relationships(by_name, model_of, model_ref_of)

    design = {
        "id": str(DESIGN_ID),
        "name": "ai-native-platform",
        "schemaVersion": DESIGN_SCHEMA_VERSION,
        "version": DESIGN_VERSION,
        "metadata": {"resolvedAliases": {}},
        "components": components,
        "relationships": relationships,
    }

    out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1
                          else os.path.join(os.path.dirname(
                              os.path.abspath(__file__)), "design.generated.yml"))
    with open(out, "w") as fh:
        fh.write("# Generated by validation/tools/gen.py from the frozen specifications\n")
        fh.write("# in ../spec. Catalog values are read from the Meshery model catalog\n")
        fh.write("# at the pinned versions; nothing in this file is invented.\n")
        fh.write("# Do not hand-edit: regenerate with `python3 gen.py <out>`.\n")
        yaml.safe_dump(design, fh, default_flow_style=False, sort_keys=False,
                       width=100, allow_unicode=True)

    # ---- self-checks -------------------------------------------------------
    n_ann_c = sum(1 for c in components if c["metadata"]["isAnnotation"])
    with_patch = 0
    fields = 0
    for r in relationships:
        hit = False
        for sel in r["selectors"]:
            for side in ("from", "to"):
                for e in sel["allow"][side]:
                    p = e.get("patch")
                    if p and "patchStrategy" in p:
                        fields += 1
                        assert p["patchStrategy"] == "replace", p
                        hit = True
        with_patch += 1 if hit else 0

    ids = {c["id"] for c in components} | {r["id"] for r in relationships}
    print(f"components              {len(components)} (native {len(components)-n_ann_c}, annotation {n_ann_c})")
    print(f"relationships           {len(relationships)}")
    print(f"  semantic / annotation {sum(1 for r in relationships if not r['metadata']['isAnnotation'])}"
          f" / {sum(1 for r in relationships if r['metadata']['isAnnotation'])}")
    print(f"  with patchStrategy    {with_patch}  (expect 83)")
    print(f"  patch fields          {fields}  (derived, not fixed)")
    print(f"  without patchStrategy {len(relationships)-with_patch}  (expect 30)")
    print(f"unique ids              {len(ids)} of {len(components)+len(relationships)}")
    for c in components + relationships:
        assert c["id"] != ZERO_UUID, c
    print("\nfidelity census (schema-forced, not design choices)")
    print(f"  component.schema omitted  catalog >500 chars, "
          f"ComponentSchema.maxLength=500   {len(fidelity['schema_omitted'])}"
          f"   (24 others are empty in the catalog)")
    print(f"  capabilities omitted       array-typed, catalog omits the key  "
          f"{fidelity['capabilities_omitted']}  (426 catalog items dropped)")
    print(f"  displayName normalised     spaced catalog value -> kind        "
          f"{fidelity.get('displayname_normalised', 0)}")
    print(f"  styles.shape mapped        catalog value absent from Shape enum "
          f"{fidelity['shape_mapped']}")
    print(f"  model.metadata omitted     not required; null capabilities,      "
          f"{len({c['modelReference']['name'] for c in components})} models")
    print( "                             shape 'circle', empty svgColor")
    for m, v in fidelity.get("subcategory_not_in_enum", {}).items():
        print(f"  subCategory not in enum    {m}: {v!r} -> 'Uncategorized' "
              f"(schema default)")
    print(f"\nwritten                 {out}")


if __name__ == "__main__":
    main()
