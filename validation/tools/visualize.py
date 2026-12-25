#!/usr/bin/env python3
"""Render the ai-native-platform design as a deterministic SVG architecture map."""
import argparse
import os
import sys
from xml.sax.saxutils import escape

import yaml

WIDTH = 1680
MARGIN = 30
PANEL_GAP = 20
PANEL_W = 390
HEADER_H = 96
CLUSTER_Y = 104
CLUSTER_H = 82
PANELS_Y = 208
CARD_H = 46
CARD_GAP = 8
CARD_COLS = 2
PANEL_PAD = 14
PANEL_HEADER = 54
ANNOT_PANEL_H_BASE = 46
ANNOT_CARD_H = 26
ANNOT_GAP = 6

CATEGORY = {
    "Deployment": ("Workload", "#38bdf8"),
    "StatefulSet": ("Workload", "#38bdf8"),
    "Service": ("Network", "#34d399"),
    "Ingress": ("Network", "#34d399"),
    "NetworkPolicy": ("Network policy", "#34d399"),
    "ConfigMap": ("Configuration", "#fbbf24"),
    "Secret": ("Configuration", "#fbbf24"),
    "PersistentVolumeClaim": ("Storage", "#c084fc"),
    "ServiceAccount": ("Identity & RBAC", "#f472b6"),
    "Role": ("Identity & RBAC", "#f472b6"),
    "RoleBinding": ("Identity & RBAC", "#f472b6"),
    "ResourceQuota": ("Policy & resilience", "#fb923c"),
    "LimitRange": ("Policy & resilience", "#fb923c"),
    "PodDisruptionBudget": ("Policy & resilience", "#fb923c"),
    "PriorityClass": ("Policy & resilience", "#fb923c"),
    "ValidatingAdmissionPolicy": ("Policy & resilience", "#fb923c"),
    "ValidatingAdmissionPolicyBinding": ("Policy & resilience", "#fb923c"),
    "Prometheus": ("Observability & control", "#22d3ee"),
    "Alertmanager": ("Observability & control", "#22d3ee"),
    "ServiceMonitor": ("Observability & control", "#22d3ee"),
    "PrometheusRule": ("Observability & control", "#22d3ee"),
    "MeshSync": ("Observability & control", "#22d3ee"),
    "Broker": ("Observability & control", "#22d3ee"),
    "GenericNode": ("Annotation", "#94a3b8"),
    "Section": ("Layer band", "#64748b"),
    "Credential": ("Annotation", "#94a3b8"),
    "Comment": ("Note", "#475569"),
}
CLUSTER_KINDS = {
    "Namespace",
    "PriorityClass",
    "ValidatingAdmissionPolicy",
    "ValidatingAdmissionPolicyBinding",
}
NS_ORDER = ["ns-ai-control", "ns-ai-runtime", "ns-ai-state", "ns-ai-observability"]
NS_ACCENT = {
    "ns-ai-control": "#38bdf8",
    "ns-ai-runtime": "#a78bfa",
    "ns-ai-state": "#34d399",
    "ns-ai-observability": "#fbbf24",
}
ORDER = [
    "Namespace",
    "NetworkPolicy",
    "Deployment",
    "StatefulSet",
    "Service",
    "Ingress",
    "PersistentVolumeClaim",
    "ConfigMap",
    "Secret",
    "ServiceAccount",
    "Role",
    "RoleBinding",
    "ResourceQuota",
    "LimitRange",
    "PodDisruptionBudget",
    "PriorityClass",
    "ValidatingAdmissionPolicy",
    "ValidatingAdmissionPolicyBinding",
    "MeshSync",
    "Broker",
    "Prometheus",
    "Alertmanager",
    "ServiceMonitor",
    "PrometheusRule",
]
ORDER_INDEX = {k: i for i, k in enumerate(ORDER)}


def kind_of(comp):
    return comp["component"]["kind"]


def cfg(comp):
    return comp.get("configuration") or {}


def ns_of(comp):
    return (cfg(comp).get("metadata") or {}).get("namespace") or ""


def labels_of(comp):
    return (cfg(comp).get("metadata") or {}).get("labels") or {}


def color_for(kind):
    return CATEGORY.get(kind, ("Resource", "#94a3b8"))[1]


def svg_text(x, y, text, size=11, fill="#e2e8f0", weight="400", anchor="start",
             family="Inter, ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif",
             opacity=1.0):
    return (
        f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" '
        f'opacity="{opacity}">{escape(str(text))}</text>'
    )


def rounded_card(x, y, w, h, name, sub, accent, sub_color=None, name_size=11.5,
                 sub_size=9.5, fill="#17233b", stroke="#26344f"):
    sub_color = sub_color or accent
    parts = [
        f'<g>',
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1"/>',
        f'<rect x="{x}" y="{y}" width="4" height="{h}" rx="2" fill="{accent}"/>',
        svg_text(x + 14, y + 18, name, size=name_size, weight="600"),
        svg_text(x + 14, y + 33, sub, size=sub_size, fill=sub_color, weight="500"),
        "</g>",
    ]
    return "".join(parts)


def render(doc):
    components = doc["components"]
    native = [c for c in components if not c["metadata"]["isAnnotation"]]
    annotations = [c for c in components if c["metadata"]["isAnnotation"]]
    namespaces = {
        c["displayName"]: c for c in native if kind_of(c) == "Namespace"
    }
    ns_names = [n for n in NS_ORDER if n in namespaces] + sorted(
        set(namespaces) - set(NS_ORDER)
    )

    by_ns = {n: [] for n in ns_names}
    cluster_items = []
    for comp in native:
        kind = kind_of(comp)
        if kind in CLUSTER_KINDS:
            cluster_items.append(comp)
            continue
        ns = ns_of(comp)
        by_ns.setdefault(ns, []).append(comp)

    for items in by_ns.values():
        items.sort(key=lambda c: (ORDER_INDEX.get(kind_of(c), 99), kind_of(c), c["displayName"]))
    cluster_items.sort(key=lambda c: (ORDER_INDEX.get(kind_of(c), 99), kind_of(c), c["displayName"]))
    annotations.sort(key=lambda c: (kind_of(c), c["displayName"]))

    max_rows = max(
        (len(items) + CARD_COLS - 1) // CARD_COLS for items in by_ns.values()
    ) if by_ns else 1
    panel_h = PANEL_HEADER + PANEL_PAD + max_rows * (CARD_H + CARD_GAP) + PANEL_PAD

    annot_cols = 5
    annot_rows = (len(annotations) + annot_cols - 1) // annot_cols
    annot_panel_h = ANNOT_PANEL_H_BASE + annot_rows * (ANNOT_CARD_H + ANNOT_GAP) + 10

    y_annot = PANELS_Y + panel_h + 24
    height = y_annot + annot_panel_h + 24

    out = []
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
        f'viewBox="0 0 {WIDTH} {height}" role="img" aria-label="AI-Native Platform Meshery design architecture">'
    )
    out.append('<defs>')
    out.append('<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">'
               '<stop offset="0" stop-color="#0b1220"/><stop offset="1" stop-color="#0f172a"/></linearGradient>')
    out.append('</defs>')
    out.append(f'<rect width="{WIDTH}" height="{height}" fill="url(#bg)"/>')

    version = doc.get("version", "")
    rel_count = len(doc.get("relationships", []))
    out.append(svg_text(MARGIN, 42, "AI-Native Platform", size=28, weight="700"))
    out.append(svg_text(
        MARGIN, 66,
        f"Meshery design {version}  ·  {len(components)} components "
        f"({len(native)} native · {len(annotations)} annotation)  ·  {rel_count} relationships",
        size=13.5, fill="#94a3b8",
    ))
    out.append(svg_text(
        WIDTH - MARGIN, 42, "ns-ai-control", size=12, fill=NS_ACCENT["ns-ai-control"], anchor="end", weight="600"
    ))
    out.append(svg_text(
        WIDTH - MARGIN - 140, 42, "ns-ai-runtime", size=12, fill=NS_ACCENT["ns-ai-runtime"], anchor="end", weight="600"
    ))
    out.append(svg_text(
        WIDTH - MARGIN - 260, 42, "ns-ai-state", size=12, fill=NS_ACCENT["ns-ai-state"], anchor="end", weight="600"
    ))
    out.append(svg_text(
        WIDTH - MARGIN - 380, 42, "ns-ai-observability", size=12, fill=NS_ACCENT["ns-ai-observability"],
        anchor="end", weight="600",
    ))

    # Cluster scope strip
    out.append(
        f'<rect x="{MARGIN}" y="{CLUSTER_Y}" width="{WIDTH - 2 * MARGIN}" height="{CLUSTER_H}" '
        f'rx="12" fill="#111c33" stroke="#24324d"/>'
    )
    out.append(svg_text(MARGIN + 16, CLUSTER_Y + 23, "CLUSTER SCOPE", size=10, fill="#64748b", weight="700"))
    shown = []
    shown.append(("Namespaces ×4", "Namespace", NS_ACCENT["ns-ai-control"]))
    for comp in cluster_items:
        kind = kind_of(comp)
        if kind == "Namespace":
            continue
        shown.append((comp["displayName"], kind, color_for(kind)))
    slot_w = (WIDTH - 2 * MARGIN - 32) // max(len(shown), 1)
    for i, (name, kind, accent) in enumerate(shown):
        x = MARGIN + 16 + i * slot_w
        out.append(rounded_card(
            x, CLUSTER_Y + 31, slot_w - 12, 40, name, kind, accent, name_size=11, sub_size=9, fill="#16233d"
        ))

    # Namespace panels
    for i, ns_name in enumerate(ns_names):
        x = MARGIN + i * (PANEL_W + PANEL_GAP)
        accent = NS_ACCENT.get(ns_name, "#38bdf8")
        items = by_ns.get(ns_name, [])
        out.append(
            f'<rect x="{x}" y="{PANELS_Y}" width="{PANEL_W}" height="{panel_h}" rx="12" '
            f'fill="#111c33" stroke="#24324d"/>'
        )
        out.append(f'<rect x="{x}" y="{PANELS_Y}" width="{PANEL_W}" height="4" rx="2" fill="{accent}"/>')
        out.append(svg_text(x + 16, PANELS_Y + 28, ns_name, size=15, weight="700"))
        zones = labels_of(namespaces.get(ns_name, {}))
        zone = zones.get("ai-native-platform/zone", "")
        meta = f"{len(items)} native resources"
        if zone:
            meta += f"  ·  zone={zone}"
        out.append(svg_text(x + 16, PANELS_Y + 46, meta, size=10.5, fill="#94a3b8"))
        inner_w = PANEL_W - 2 * PANEL_PAD
        card_w = (inner_w - CARD_GAP * (CARD_COLS - 1)) // CARD_COLS
        for idx, comp in enumerate(items):
            row, col = divmod(idx, CARD_COLS)
            cx = x + PANEL_PAD + col * (card_w + CARD_GAP)
            cy = PANELS_Y + PANEL_HEADER + row * (CARD_H + CARD_GAP)
            kind = kind_of(comp)
            out.append(rounded_card(
                cx, cy, card_w, CARD_H, comp["displayName"], kind, color_for(kind), name_size=11.8, sub_size=9.4
            ))

    # Annotation panel
    out.append(
        f'<rect x="{MARGIN}" y="{y_annot}" width="{WIDTH - 2 * MARGIN}" height="{annot_panel_h}" '
        f'rx="12" fill="#111c33" stroke="#24324d"/>'
    )
    out.append(svg_text(
        MARGIN + 16, y_annot + 26,
        f"ANNOTATION LAYERS  ·  {len(annotations)} declared intent nodes (not deployed)",
        size=10.5, fill="#94a3b8", weight="700",
    ))
    out.append(svg_text(
        WIDTH - MARGIN - 16, y_annot + 26,
        "Layers 1-5, section bands, credential and notes",
        size=10, fill="#64748b", anchor="end",
    ))
    a_inner = WIDTH - 2 * MARGIN - 32
    a_card_w = (a_inner - (annot_cols - 1) * 8) // annot_cols
    for idx, comp in enumerate(annotations):
        row, col = divmod(idx, annot_cols)
        ax = MARGIN + 16 + col * (a_card_w + 8)
        ay = y_annot + ANNOT_PANEL_H_BASE + row * (ANNOT_CARD_H + ANNOT_GAP)
        kind = kind_of(comp)
        accent = color_for(kind)
        out.append(
            f'<rect x="{ax}" y="{ay}" width="{a_card_w}" height="{ANNOT_CARD_H}" rx="6" '
            f'fill="#16233d" stroke="#22304a"/>'
        )
        out.append(f'<circle cx="{ax + 11}" cy="{ay + 13}" r="3" fill="{accent}"/>')
        out.append(svg_text(ax + 20, ay + 16.5, f"{comp['displayName']}  ·  {kind}", size=10, fill="#cbd5e1"))

    out.append("</svg>")
    return "\n".join(out) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Render the design architecture as SVG")
    parser.add_argument("design", nargs="?", default="generated/design.yml")
    parser.add_argument("--out", default="docs/images/architecture.svg")
    args = parser.parse_args()

    with open(args.design) as fh:
        doc = yaml.safe_load(fh)
    svg = render(doc)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w") as fh:
        fh.write(svg)
    print(f"wrote {args.out} ({len(svg)} bytes)")


if __name__ == "__main__":
    main()
