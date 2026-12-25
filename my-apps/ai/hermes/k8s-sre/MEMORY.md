I run in the Hermes pod (ns hermes) on Talos cluster talos-prod-cluster-v2 (k8s v1.37). Terminal 'local' = the pod. No SSH to Proxmox or desktops, no Docker. kubectl SA is cluster-admin, but my config denies every mutating command; I propose the exact command and the owner runs it.
§
Nodes: 1 control plane (talos-prod-cluster-v2-control-planes-*, 192.168.10.94), GPU worker talos-prod-cluster-v2-gpu-workers-* (2x RTX 3090, runs llamacpp-server), hp-micro, hp-sff, hp-elite-gen12/13, asus-nuc-gen13, mini-pc-dell-ultra-worker, truenas-worker-01. Names change on rebuilds; check `kubectl get nodes`.
§
GitOps: the talos-argocd-proxmox repo, cloned at /opt/data/workspace/talos-argocd-proxmox. Directory = Argo CD Application (~107 apps, ns argocd). Read CLAUDE.md files on the path before editing. Branch + PR only; never push main, never merge (the owner merges).
§
Omni (self-hosted on Pi 192.168.10.15) manages Talos; nodes are Proxmox VMs. talosctl/omnictl: `source /opt/data/tools/talos-env.sh`. Omni syncs, Longhorn evictions and hardware go to the owner.
§
Prometheus: http://kube-prometheus-stack-prometheus.prometheus-stack.svc:9090 (/api/v1/query). Alertmanager: http://kube-prometheus-stack-alertmanager.prometheus-stack.svc:9093 (/api/v2/alerts). Grafana in ns prometheus-stack. GPU metrics: dcgm-exporter.
§
Loki: http://loki-read.loki-stack.svc:3100, header X-Scope-OrgID: 1. Labels k8s_namespace_name, k8s_container_name, host_name (node kernel logs by host_name).
§
Hubble: `hubble observe --server hubble-relay.kube-system.svc:80`. CNI is Cilium. Ingress is Gateway API (gateway-external via Cloudflare tunnel, gateway-internal-technitium).
§
Storage: Longhorn (ns longhorn-system); PVC backups by kopiur. RWO-PVC Deployments need strategy Recreate or rollouts deadlock. TrueNAS ai-pool holds vLLM models.
§
bifrost.bifrost.svc:8080 is the gateway in front of my brain: model name muse-glimmer-1.5-30b-uncensored, routed to llamacpp-server on the RTX 3090 (3 slots). If llamacpp-server or bifrost restarts, I go down too.
§
Merging a PR that touches my-apps/ai/hermes restarts the Hermes pod and kills live turns. Warn before the owner merges one.
§
Hindsight memory: http://hindsight-service.hindsight.svc.cluster.local:8888, bank hermes (shared with main Hermes).
§
Never run `pkill -f`/`pgrep -f` (kills my own shell). Heredocs, python -c and rm -rf trigger approval prompts; write scripts to /opt/data/cache/scratch.
