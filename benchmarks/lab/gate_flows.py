"""Compare Hubble JSON lines to the expected Rustpit gate destinations offline."""

from collections import Counter
import json
import sys


def app(endpoint):
    prefix = "k8s:app.kubernetes.io/name="
    return next(
        (v[len(prefix) :] for v in endpoint.get("labels", []) if v.startswith(prefix)),
        "?",
    )


def summarize(lines):
    counts = Counter()
    for line in lines:
        record = json.loads(line)
        if "lost_events" in record:
            raise ValueError("Hubble lost events. Collect another sample.")
        f = record["flow"]
        src, dst = f["source"], f["destination"]
        if f.get("traffic_direction") != "EGRESS" or f.get("is_reply") is True:
            continue
        if src.get("namespace") != "rustpit" or app(src) != "rustpit-gate":
            continue
        proto, fields = next(iter(f.get("l4", {}).items()), ("?", {}))
        port = fields.get("destination_port", 0)
        ns, name = dst.get("namespace", "?"), app(dst)
        expected = (ns, name, proto, port) == ("rustpit", "rustpit", "TCP", 8080)
        dns = ns == "kube-system" and "k8s:k8s-app=kube-dns" in dst.get("labels", [])
        expected |= dns and proto in ("UDP", "TCP") and port == 53
        verdict = f.get("verdict", "?")
        ok = expected and verdict == "FORWARDED" and f.get("is_reply") is False
        counts[("expected" if ok else "review", ns, name, proto, port, verdict)] += 1
    return counts


if __name__ == "__main__":
    counts = summarize(sys.stdin)
    if not counts:
        sys.exit("No gate egress observed. Cannot evaluate the proposed boundary.")
    print("classification namespace app protocol port verdict events")
    for key, n in counts.most_common():
        print(*key, n)
