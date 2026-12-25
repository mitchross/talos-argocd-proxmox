"""ARTEX stays internal, keyless and closed: guards for the security properties of its manifests."""
from pathlib import Path
import re
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "my-apps/development/artex"
DIGEST = re.compile(r"^ghcr\.io/baarai/artex:v?\d+\.\d+\.\d+@sha256:[0-9a-f]{64}$")


def render():
    out = subprocess.run(["kustomize", "build", str(APP)], check=True, capture_output=True, text=True).stdout
    return [d for d in yaml.safe_load_all(out) if d]


class ArtexManifestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = render()

    def get(self, kind, name):
        return next(d for d in self.docs if d["kind"] == kind and d["metadata"]["name"] == name)

    def of_kind(self, kind):
        return [d for d in self.docs if d["kind"] == kind]

    def test_server_identity_and_flags(self):
        pod = self.get("Deployment", "artex")["spec"]["template"]["spec"]
        self.assertIs(pod["automountServiceAccountToken"], False)
        for field in ("hostNetwork", "hostPID", "hostIPC", "serviceAccountName"):
            self.assertNotIn(field, pod)
        self.assertNotIn("fsGroup", pod["securityContext"])
        self.assertEqual(pod["securityContext"]["seccompProfile"], {"type": "RuntimeDefault"})
        (container,) = pod["containers"]
        sc = container["securityContext"]
        self.assertIs(sc["allowPrivilegeEscalation"], False)
        self.assertEqual(sc["capabilities"]["drop"], ["ALL"])
        self.assertEqual(sorted(sc["capabilities"]["add"]),
                         ["CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID"])
        args = container["args"]
        self.assertEqual(args[args.index("-proxy") + 1], "127.0.0.1:8788")
        self.assertEqual(args[args.index("-exec-uid") + 1], "10001")
        self.assertEqual(args[args.index("-exec-gid") + 1], "10001")
        self.assertEqual([p["containerPort"] for p in container["ports"]], [8787])
        volumes = {v["name"]: v for v in pod["volumes"]}
        self.assertTrue(all("persistentVolumeClaim" in v for v in volumes.values()))
        self.assertEqual(sorted(m["mountPath"] for m in container["volumeMounts"]), ["/app/data", "/app/keys"])

    def test_rwo_singletons_recreate(self):
        # Root CLAUDE.md: Deployments with RWO PVCs use Recreate, never RollingUpdate.
        for dep in self.of_kind("Deployment"):
            with self.subTest(dep["metadata"]["name"]):
                self.assertEqual(dep["spec"]["replicas"], 1)
                self.assertEqual(dep["spec"]["strategy"], {"type": "Recreate"})

    def test_official_image_pinned_by_digest(self):
        (container,) = self.get("Deployment", "artex")["spec"]["template"]["spec"]["containers"]
        self.assertRegex(container["image"], DIGEST)
        self.assertNotIn("mitchross", container["image"])

    def test_only_the_ui_is_routed_internally(self):
        ports = [p["port"] for s in self.of_kind("Service") for p in s["spec"]["ports"]]
        self.assertNotIn(8788, ports)
        (route,) = self.of_kind("HTTPRoute")
        self.assertNotIn("labels", route["metadata"])
        self.assertNotIn("annotations", route["metadata"])
        self.assertEqual(route["spec"]["parentRefs"], [{
            "group": "gateway.networking.k8s.io", "kind": "Gateway", "name": "gateway-internal-technitium",
            "namespace": "gateway", "sectionName": "https"}])
        self.assertEqual(route["spec"]["hostnames"], ["artex.vanillax.me"])
        self.assertEqual([b["port"] for r in route["spec"]["rules"] for b in r["backendRefs"]], [8787])
        self.assertFalse([d for d in self.docs if d["kind"] in ("Gateway", "Ingress", "TLSRoute", "TCPRoute")])
        for svc in self.of_kind("Service"):
            with self.subTest(svc["metadata"]["name"]):
                self.assertNotIn(svc["spec"].get("type", "ClusterIP"), ("LoadBalancer", "NodePort"))

    def test_llm_is_local_qwen4_without_keys(self):
        (cm,) = self.of_kind("ConfigMap")
        data = cm["data"]
        self.assertEqual(data["ARTEX_LLM_PROVIDER"], "ollama")
        self.assertEqual(data["ARTEX_LLM_BASE_URL"], "http://vllm-service.vllm.svc.cluster.local:8080/v1")
        self.assertEqual(data["ARTEX_LLM_MODEL"], "muse-glimmer-1.5-30b-uncensored")
        self.assertEqual(data["ARTEX_LLM_PRIVATE_ENDPOINTS"], "vllm-service.vllm.svc.cluster.local:8080")
        self.assertEqual(data["ARTEX_UPDATE_CHECK"], "0")
        env = self.get("Deployment", "artex")["spec"]["template"]["spec"]["containers"][0]["env"]
        self.assertEqual([e["name"] for e in env], ["ARTEX_PG_DSN"])
        (es,) = self.of_kind("ExternalSecret")
        self.assertEqual([d["remoteRef"]["property"] for d in es["spec"]["data"]], ["artex_db_password"])

    def test_sandbox_off_with_no_escape_hatches(self):
        data = self.of_kind("ConfigMap")[0]["data"]
        self.assertEqual(data["ARTEX_SANDBOX"], "off")
        self.assertEqual(data["ARTEX_DNS_RESOLVERS"], "off")
        self.assertEqual(sorted(data), sorted([
            "ARTEX_JWT_KEY_DIR", "ARTEX_LLM_PROVIDER", "ARTEX_LLM_BASE_URL", "ARTEX_LLM_MODEL",
            "ARTEX_LLM_PRIVATE_ENDPOINTS", "ARTEX_NOISE_PROFILE", "ARTEX_UPDATE_CHECK", "ARTEX_SANDBOX",
            "ARTEX_DNS_RESOLVERS"]))
        for forbidden in ("ARTEX_ALLOW_UNISOLATED", "ARTEX_LLM_PROXY", "ARTEX_RUNNER_URL", "ARTEX_RUNNER_TOKEN",
                          "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            self.assertNotIn(forbidden, data)
        args = self.get("Deployment", "artex")["spec"]["template"]["spec"]["containers"][0]["args"]
        self.assertFalse([a for a in args if "no-isolation" in a])

    def test_renovate_never_automerges_artex(self):
        config = (ROOT / ".github/renovate.json5").read_text()
        rules = re.findall(r"\{[^{}]*'ghcr\.io/baarai/artex'[^{}]*\}", config)
        self.assertEqual(len(rules), 1)
        self.assertIn("automerge: false", rules[0])

    def test_network_rules_are_the_allow_list(self):
        def flows(name, direction):
            spec = self.get("CiliumNetworkPolicy", name)["spec"]
            return [(sorted(k for k in rule if k != "toPorts"),
                     sorted((p["port"], p["protocol"]) for tp in rule["toPorts"] for p in tp["ports"]))
                    for rule in spec.get(direction, [])]
        self.assertEqual(sorted(c["metadata"]["name"] for c in self.of_kind("CiliumNetworkPolicy")),
                         ["artex-app", "artex-kopiur-movers", "artex-postgres"])
        self.assertEqual(flows("artex-app", "ingress"), [(["fromEntities"], [("8787", "TCP")])])
        self.assertEqual(flows("artex-app", "egress"), [(["toEndpoints"], [("5432", "TCP")]),
                                                        (["toEndpoints"], [("8000", "TCP")])])
        vllm = self.get("CiliumNetworkPolicy", "artex-app")["spec"]["egress"][1]["toEndpoints"]
        self.assertEqual(vllm, [{"matchLabels": {"k8s:io.kubernetes.pod.namespace": "vllm", "app": "llamacpp-server"}}])
        self.assertEqual(flows("artex-postgres", "ingress"), [(["fromEndpoints"], [("5432", "TCP")])])
        self.assertEqual(flows("artex-kopiur-movers", "egress"), [(["toCIDR"], [("30292", "TCP")]),
                                                                  (["toEntities"], [("6443", "TCP")])])

    def test_mixed_owner_data_mover_is_privileged(self):
        ns = self.get("Namespace", "artex")["metadata"]
        self.assertEqual(ns["annotations"]["kopiur.home-operations.com/privileged-movers"], "true")
        for kind, name in (("SnapshotPolicy", "artex-data"), ("Restore", "artex-data-restore")):
            with self.subTest(name):
                mover = self.get(kind, name)["spec"]["mover"]
                self.assertIs(mover["privilegedMode"], True)
                self.assertEqual(mover["securityContext"]["runAsUser"], 0)

    def test_policies_allow_no_world_or_cluster(self):
        for cnp in self.of_kind("CiliumNetworkPolicy"):
            spec = cnp["spec"]
            for rule in spec.get("ingress", []) + spec.get("egress", []):
                with self.subTest(cnp["metadata"]["name"]):
                    for field in ("fromEntities", "toEntities"):
                        self.assertFalse(set(rule.get(field, [])) & {"all", "world", "cluster", "host", "remote-node"})
                    self.assertNotIn("toFQDNs", rule)
                    self.assertTrue(rule.get("toPorts"), "every rule names its ports")
        cidrs = [c for cnp in self.of_kind("CiliumNetworkPolicy") for r in cnp["spec"].get("egress", [])
                 for c in r.get("toCIDR", []) + [s["cidr"] for s in r.get("toCIDRSet", [])]]
        self.assertEqual(cidrs, ["192.168.10.133/32"])
        movers = self.get("CiliumNetworkPolicy", "artex-kopiur-movers")["spec"]
        self.assertEqual(movers["endpointSelector"], {"matchLabels": {"app.kubernetes.io/managed-by": "kopiur"}})

    def test_every_pvc_is_backed_up(self):
        pvcs = {p["metadata"]["name"] for p in self.of_kind("PersistentVolumeClaim")}
        sources = {s["pvc"]["name"] for p in self.of_kind("SnapshotPolicy") for s in p["spec"]["sources"]}
        self.assertEqual(pvcs, sources)
        self.assertEqual(pvcs, {"artex-data", "artex-keys", "artex-postgres-16-data"})


if __name__ == "__main__":
    unittest.main()
