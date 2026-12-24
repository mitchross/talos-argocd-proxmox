#!/usr/bin/env bash
set -euo pipefail

# Bootstrap ArgoCD Script
# This script works around kustomize --enable-helm compatibility issues
# by using Helm directly, then letting ArgoCD self-manage
#
# Prerequisites:
#   1. Gateway API CRDs must be applied
#   2. Cilium must be installed (provides CNI networking)
#   3. 1Password secrets must be pre-seeded
#
# See README.md for the full bootstrap sequence.

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
ROOT_DIR="$( cd "$SCRIPT_DIR/.." && pwd )"

# Expected Cilium version — must match infrastructure/networking/cilium/kustomization.yaml
EXPECTED_CILIUM_VERSION="$(awk '
  $1 == "version:" { version = $2 }
  END {
    if (version == "") exit 1
    print version
  }
' "$ROOT_DIR/infrastructure/networking/cilium/kustomization.yaml")"

if command -v cilium > /dev/null 2>&1; then
  CILIUM_CMD="cilium"
elif command -v cilium-cli > /dev/null 2>&1; then
  CILIUM_CMD="cilium-cli"
else
  CILIUM_CMD=""
fi

echo "🚀 Bootstrapping ArgoCD with sync waves..."

# Pre-flight: Verify Cilium is installed and healthy at the correct version
echo ""
echo "🔍 Pre-flight: Checking Cilium..."

if [ -z "$CILIUM_CMD" ]; then
  echo "❌ Cilium CLI not found. Install either 'cilium' or 'cilium-cli' first: https://docs.cilium.io/en/stable/gettingstarted/k8s-install-default/"
  exit 1
fi

if ! "$CILIUM_CMD" status --wait --wait-duration 30s &> /dev/null; then
  echo "❌ Cilium is not healthy."
  echo ""
  echo "   This script installs ArgoCD; it does not install the prerequisite CNI."
  echo "   Run README.md → Rebuild and Bootstrap → Step 5 exactly, then rerun this script."
  echo ""
  exit 1
fi

RUNNING_VERSION=$(kubectl get ds cilium -n kube-system -o jsonpath='{.spec.template.spec.containers[0].image}' 2>/dev/null | sed -E 's/.*:v([0-9]+\.[0-9]+\.[0-9]+).*/\1/' || true)

if [ -n "$RUNNING_VERSION" ] && [ "$RUNNING_VERSION" != "$EXPECTED_CILIUM_VERSION" ]; then
  echo "⚠️  WARNING: Cilium version mismatch!"
  echo "   Running:  $RUNNING_VERSION"
  echo "   Expected: $EXPECTED_CILIUM_VERSION (from Helm chart)"
  echo ""
  echo "   ArgoCD Wave 0 will upgrade Cilium $RUNNING_VERSION → $EXPECTED_CILIUM_VERSION"
  echo "   This in-place upgrade can corrupt BPF state and break new pod networking."
  echo ""
  echo "   Stop and reconcile Cilium with README.md → Rebuild and Bootstrap → Step 5."
  echo ""
  read -p "   Continue anyway? (y/N) " -n 1 -r
  echo ""
  if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    exit 1
  fi
else
  echo "✅ Cilium $RUNNING_VERSION is healthy and matches Helm chart ($EXPECTED_CILIUM_VERSION)"
fi

# Step 1: Create namespace
echo ""
echo "📦 Creating argocd namespace..."
kubectl apply -f "$ROOT_DIR/infrastructure/controllers/argocd/namespace.yaml"

# Step 1.25: Install the CRDs from the same Argo CD tag as the runtime.
# The chart bundles v3.5.x CRDs; values.yaml disables those so bootstrap
# and GitOps both use the vendored v3.6.6 schemas from this repo.
echo ""
echo "🧩 Installing ArgoCD v3.6.6 CRDs..."
kubectl apply --server-side --force-conflicts \
  -k "$ROOT_DIR/infrastructure/controllers/argocd/crds"
kubectl wait --for=condition=established --timeout=60s \
  crd/applications.argoproj.io \
  crd/applicationsets.argoproj.io \
  crd/appprojects.argoproj.io

# Step 1.5: Ensure the argocd-redis auth secret exists.
# values.yaml disables the chart's redis-secret-init hook, so on a fresh cluster redis
# crashes on the missing Secret and the install wedges; create it idempotently here.
echo ""
echo "🔑 Ensuring argocd-redis auth secret exists..."
if ! kubectl get secret argocd-redis -n argocd > /dev/null 2>&1; then
  kubectl create secret generic argocd-redis -n argocd \
    --from-literal=auth="$(openssl rand -base64 32)"
  echo "   ✅ created argocd-redis"
else
  echo "   ✅ argocd-redis already present"
fi

# Step 2: Install ArgoCD using Helm
echo ""
echo "⎈ Installing ArgoCD via Helm..."
# shellcheck disable=SC2016 # The bcrypt hash must remain literal.
if ! helm upgrade --install argocd argo-cd \
  --repo https://argoproj.github.io/argo-helm \
  --version 10.20.14 \
  --namespace argocd \
  --values "$ROOT_DIR/infrastructure/controllers/argocd/values.yaml" \
  --wait \
  --timeout 10m \
  --set 'configs.secret.argocdServerAdminPassword=$2a$10$KjM2oz7Et5Ai9JLB4mry6.rfFF0IJfCWuaD2XJ/2sr6oQGcszf8cO'; then
  # A re-run can hit a benign server-side-apply conflict on argocd-secret (argocd-server owns
  # .data.admin.passwordMtime); root.yaml self-management owns it. Only abort if ArgoCD isn't running.
  if kubectl wait --for=condition=Available deployment/argocd-server -n argocd --timeout=10s > /dev/null 2>&1; then
    echo "⚠️  Helm reported a conflict, but argocd-server is already Available."
    echo "    This is expected on a re-run — continuing to self-management (root.yaml)."
  else
    echo "❌ Helm install failed and argocd-server is not Available. Aborting."
    exit 1
  fi
fi

# Step 3: Wait for CRDs to be established
echo ""
echo "⏳ Waiting for ArgoCD CRDs to be established..."
kubectl wait --for condition=established --timeout=60s crd/applications.argoproj.io

# Step 4: Wait for ArgoCD server to be ready
echo ""
echo "⏳ Waiting for ArgoCD server to be available..."
kubectl wait --for=condition=Available deployment/argocd-server -n argocd --timeout=300s

# Step 4b: Hand field ownership to Argo CD
# Helm 4 applies server-side as manager "helm". Fields it owns survive later removal
# from values.yaml, and SSA diffs then fail (e.g. env value + valueFrom on one key).
echo ""
echo "🔑 Dropping the bootstrap \"helm\" field manager from Argo CD objects..."
if command -v jq > /dev/null 2>&1; then
  for scope in "-n argocd configmaps,secrets,services,serviceaccounts,deployments,statefulsets,roles,rolebindings,networkpolicies" \
               "clusterroles,clusterrolebindings,customresourcedefinitions"; do
    # shellcheck disable=SC2086 # $scope holds the namespace flag and the kind list.
    kubectl get $scope -l app.kubernetes.io/part-of=argocd --show-managed-fields -o json \
      | jq -c '.items[] | . as $o | [.metadata.managedFields | to_entries | reverse[] | select(.value.manager == "helm")
          | {op: "test", path: "/metadata/managedFields/\(.key)/manager", value: "helm"},
            {op: "remove", path: "/metadata/managedFields/\(.key)"}] as $ops
          | select($ops | length > 0)
          | {ref: "\($o.kind)/\($o.metadata.name)", ns: ($o.metadata.namespace // ""), ops: $ops}' \
      | while read -r item; do
          ns=$(jq -r .ns <<< "$item")
          kubectl ${ns:+-n "$ns"} patch "$(jq -r .ref <<< "$item")" --type=json -p "$(jq -c .ops <<< "$item")" > /dev/null
        done
  done
  echo "   ✅ argocd-controller is now the only applier"
else
  echo "   ⚠️  jq not found; skipped. Later removals from values.yaml may not reach the live objects."
fi

# Step 5: The ArgoCD HTTPRoute deploys with the Gateway at Wave 4 (infrastructure/networking/gateway/)

# Step 6: Apply root application to start GitOps self-management
echo ""
echo "🔄 Deploying root application (enables self-management)..."
kubectl apply -f "$ROOT_DIR/infrastructure/controllers/argocd/root.yaml"

echo ""
echo "✅ ArgoCD bootstrap complete!"
echo ""
echo "📊 ArgoCD will now sync applications in this order:"
echo "   Wave 0: Cilium (networking), 1Password Connect, External Secrets"
echo "   Wave 1: cert-manager, Longhorn (storage), Snapshot Controller"
echo "   Wave 2: kopiur operator (Kopia-native backup operator + volume populator)"
echo "   Wave 3: kopiur config (ClusterRepository, cred fanout, snapclass)"
echo "   Wave 4: Infrastructure AppSet + Database AppSet (plain Postgres restores via kopiur)"
echo "   Wave 5: Monitoring AppSet (Prometheus, Grafana, Loki, Tempo)"
echo "   Wave 6: OTEL Operator, observability overlays + user workloads (backed-up PVCs hydrate via restore-before-bind)"
echo ""
echo "🔍 Monitor progress with:"
echo "   kubectl get applications -n argocd -w"
echo ""
echo "🌐 Access ArgoCD UI:"
echo "   kubectl port-forward svc/argocd-server -n argocd 8080:443"
echo "   Open: https://localhost:8080"
echo ""
echo "🔑 Admin password is pre-configured via Helm values (no initial-admin-secret needed)"
echo ""
