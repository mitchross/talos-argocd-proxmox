#!/usr/bin/env python3
"""Validate kopiur backup coverage against a RENDERED manifest stream.

kopiur has no `/audit` ledger and there is no runtime admission gate, so this is
the CI guard that catches silent backup/restore gaps.

Runs on the rendered kustomize stream (so Helm-rendered PVCs — gitea, tubesync —
are covered, which a static grep of *.yaml cannot do).

    python3 scripts/validate-kopiur-coverage.py /tmp/all-manifests.yaml

HARD FAILS (exit 1):
  [dsr]     A backed-up PVC (target of a kopiur SnapshotPolicy) whose
            spec.dataSourceRef does NOT point at a kopiur Restore → it recreates
            EMPTY in DR. Operator-owned PVCs are also valid when a matching
            Restore.target.pvc creates that exact claim from the same policy.
            The single most dangerous silent gap.
  [nslabel] A namespace containing a SnapshotPolicy that lacks the
            `kopiur.home-operations.com/repo: cluster-kopia` label → the
            ClusterExternalSecret won't fan the repo creds in; the mover can't auth.
  [mover]   A SnapshotPolicy/Restore with no spec.mover security context (neither
            securityContext nor inheritSecurityContextFrom) → likely PermissionDenied
            (the #1 kopiur gotcha — see docs/domains/storage/kopiur-mover-permissions.md).
  [gap]     Any non-system PVC neither backed up nor backup-exempt → add a kopiur
            stub or mark backup-exempt with a reason.
  [exempt]  A backup-exempt PVC missing the fully-qualified reason annotation
            (nothing else enforces it, so the reason stays greppable).

WARNINGS (printed, exit 0):
  [dsr]     Explicitly annotated operator-owned PVC with documented manual DR.
"""
import sys

try:
    import yaml
except ImportError:
    sys.stderr.write("pyyaml required: pip3 install pyyaml\n")
    sys.exit(2)

KOPIUR_GROUP = "kopiur.home-operations.com"
REPO_LABEL = "kopiur.home-operations.com/repo"
REPO_LABEL_VAL = "cluster-kopia"
EXEMPT_LABEL = "backup-exempt"
EXEMPT_REASON = "storage.vanillax.dev/backup-exempt-reason"
# Opt-out from restore-before-bind for a PVC an OPERATOR creates (Strimzi builds the Kafka PVC from the CR, so it is
# never rendered); backups still run, DR is manual. Annotated, not silent: [dsr] fails unless the decision is written down.
OPERATOR_PVC_ANN = "storage.vanillax.dev/operator-owned-pvc"
OPERATOR_PVC_REASON = "storage.vanillax.dev/no-restore-before-bind-reason"
SYSTEM_NS = {
    "kube-system", "argocd", "longhorn-system", "kopiur-system", "cert-manager",
    "external-secrets", "kube-node-lease", "kube-public", "monitoring", "gateway",
    "1passwordconnect",
}


def meta(d, key):
    return (d.get("metadata") or {}).get(key)


def labels_of(d):
    return (d.get("metadata") or {}).get("labels") or {}


def anns_of(d):
    return (d.get("metadata") or {}).get("annotations") or {}


def has_mover_sc(d):
    mover = (d.get("spec") or {}).get("mover") or {}
    return bool(mover.get("securityContext") or mover.get("inheritSecurityContextFrom"))


def restore_link_errors(pvc, restores_by_name, expected_policy=None):
    """Check the named restore, not just the API group/kind of the pointer."""
    ns, name = meta(pvc, "namespace"), meta(pvc, "name")
    ref = (pvc.get("spec") or {}).get("dataSourceRef") or {}
    target_ns = ref.get("namespace") or ns
    if target_ns != ns:
        return [f"[dsr]     PVC {ns}/{name}: cross-namespace Restore is outside this repository's restore contract"]
    restore = restores_by_name.get((target_ns, ref.get("name")))
    if restore is None:
        return [f"[dsr]     PVC {ns}/{name}: named Restore {target_ns}/{ref.get('name')} was not rendered"]
    spec = restore.get("spec") or {}
    errors = []
    if "populator" not in (spec.get("target") or {}):
        errors.append(f"[dsr]     PVC {ns}/{name}: Restore {ref.get('name')} is not a populator target")
    policy_ref = (spec.get("source") or {}).get("fromPolicy") or {}
    if expected_policy is not None and (
        policy_ref.get("name") != expected_policy
        or (policy_ref.get("namespace") or ns) != ns
    ):
        errors.append(f"[dsr]     PVC {ns}/{name}: Restore {ref.get('name')} must use source.fromPolicy {ns}/{expected_policy}, got {policy_ref}")
    return errors


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: validate-kopiur-coverage.py <rendered-manifests.yaml>\n")
        return 2

    # kube-prometheus-stack CRDs contain a bare `=` enum value that PyYAML maps to its value-tag
    # and fails to construct; treat it as a literal scalar so the rendered stream parses.
    # libyaml parses the aggregate render about ten times faster than the pure-Python loader.
    manifest_loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    manifest_loader.add_constructor(
        "tag:yaml.org,2002:value", lambda loader, node: loader.construct_scalar(node)
    )

    with open(sys.argv[1]) as fh:
        docs = [d for d in yaml.load_all(fh, Loader=manifest_loader) if isinstance(d, dict) and d.get("kind")]

    pvcs, namespaces, policies, restores = {}, {}, [], []
    for d in docs:
        kind = d.get("kind")
        group = (d.get("apiVersion") or "").split("/")[0]
        if kind == "PersistentVolumeClaim":
            pvcs[(meta(d, "namespace"), meta(d, "name"))] = d
        elif kind == "Namespace":
            namespaces[meta(d, "name")] = d
        elif group == KOPIUR_GROUP and kind == "SnapshotPolicy":
            policies.append(d)
        elif group == KOPIUR_GROUP and kind == "Restore":
            restores.append(d)

    # Operator-owned PVCs (Kafka/Strimzi): kopiur's direct target.pvc mode restores the claim first, then the
    # operator adopts it. Index only restores whose source policy matches the PVC's SnapshotPolicy.
    restores_by_name = {(meta(r, "namespace"), meta(r, "name")): r for r in restores}
    direct_restore_pvcs = {}
    for r in restores:
        spec = r.get("spec") or {}
        target_name = (((spec.get("target") or {}).get("pvc") or {}).get("name"))
        policy_name = (((spec.get("source") or {}).get("fromPolicy") or {}).get("name"))
        if target_name and policy_name:
            direct_restore_pvcs[(meta(r, "namespace"), target_name, policy_name)] = r

    fails, warns = [], []
    backed_pvcs, backed_namespaces = set(), set()

    for p in policies:
        pns, pname = meta(p, "namespace"), meta(p, "name")
        backed_namespaces.add(pns)
        if not has_mover_sc(p):
            fails.append(f"[mover]   SnapshotPolicy {pns}/{pname}: no spec.mover security context (set the data-owner uid:gid)")
        for src in ((p.get("spec") or {}).get("sources") or []):
            pvcname = (src.get("pvc") or {}).get("name")
            if not pvcname:
                continue
            backed_pvcs.add((pns, pvcname))
            pvc = pvcs.get((pns, pvcname))
            if pvc is None:
                direct = direct_restore_pvcs.get((pns, pvcname, pname))
                panns = anns_of(p)
                if direct is None and panns.get(OPERATOR_PVC_ANN) == "true":
                    if not panns.get(OPERATOR_PVC_REASON):
                        warns.append(
                            f"[dsr]     SnapshotPolicy {pns}/{pname} declares "
                            f"{OPERATOR_PVC_ANN} but no {OPERATOR_PVC_REASON} "
                            "annotation — record why DR is manual here"
                        )
                    else:
                        warns.append(
                            f"[dsr]     SnapshotPolicy {pns}/{pname} backs up "
                            f"operator-owned PVC '{pvcname}' with no "
                            "restore-before-bind — DR is a manual step by decision"
                        )
                elif direct is None:
                    fails.append(
                        f"[dsr]     SnapshotPolicy {pns}/{pname} backs up PVC "
                        f"'{pvcname}' but neither that PVC nor a matching "
                        "Restore.target.pvc was rendered"
                    )
                continue
            dsr = (pvc.get("spec") or {}).get("dataSourceRef") or {}
            if dsr.get("apiGroup") != KOPIUR_GROUP or dsr.get("kind") != "Restore":
                fails.append(f"[dsr]     PVC {pns}/{pvcname} is backed up but dataSourceRef is not a kopiur Restore → recreates EMPTY in DR (got: {dsr or 'none'})")
                continue
            fails.extend(restore_link_errors(pvc, restores_by_name, pname))

    for r in restores:
        if not has_mover_sc(r):
            fails.append(f"[mover]   Restore {meta(r, 'namespace')}/{meta(r, 'name')}: no spec.mover security context")

    for ns in sorted(backed_namespaces):
        nd = namespaces.get(ns)
        if nd is None:
            warns.append(f"[nslabel] namespace '{ns}' has kopiur stubs but no Namespace object rendered (can't verify repo label)")
        elif labels_of(nd).get(REPO_LABEL) != REPO_LABEL_VAL:
            fails.append(f"[nslabel] namespace '{ns}' is backed up but missing label {REPO_LABEL}={REPO_LABEL_VAL} → repo creds won't fan in")

    for (pns, pname), pvc in sorted(pvcs.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
        if pns in SYSTEM_NS:
            continue
        storage_class = (pvc.get("spec") or {}).get("storageClassName", "<default>")
        lbls = labels_of(pvc)
        if (pns, pname) in backed_pvcs:
            continue
        dsr = (pvc.get("spec") or {}).get("dataSourceRef") or {}
        if dsr.get("apiGroup") == KOPIUR_GROUP and dsr.get("kind") == "Restore":
            fails.extend(restore_link_errors(pvc, restores_by_name))
        if lbls.get(EXEMPT_LABEL) == "true":
            if not anns_of(pvc).get(EXEMPT_REASON):
                fails.append(f"[exempt]  PVC {pns}/{pname} is backup-exempt but missing {EXEMPT_REASON} annotation")
            continue
        fails.append(f"[gap]     PVC {pns}/{pname} ({storage_class}) is neither backed up nor backup-exempt → review")

    print("== kopiur backup coverage ==")
    print(f"  policies={len(policies)} restores={len(restores)} pvcs={len(pvcs)} backed-namespaces={len(backed_namespaces)}")
    for w in warns:
        print(f"  WARN {w}")
    for f in fails:
        print(f"  FAIL {f}")
    if fails:
        print(f"\n{len(fails)} hard failure(s): a backup would silently fail or a PVC would recreate empty in DR.")
        return 1
    print(f"\nValidation passed ({len(warns)} warning(s), 0 broken restore links). Warnings are unresolved coverage decisions, not proof of recovery.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
