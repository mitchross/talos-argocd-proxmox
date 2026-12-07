The api pods die because DNS lookups time out, and Hubble shows their egress to CoreDNS on port 53 dropped by policy. `api-egress` does have a DNS rule, but its peer selects namespaces labelled `name: kube-system`, and kube-system only carries `kubernetes.io/metadata.name=kube-system`. So the rule matches nothing and default-deny drops the traffic. `web-egress` uses the right label and its DNS works. The wide-open ingress policy is ugly but only allows traffic in.

ANSWER: networkpolicy/api-egress:spec.egress[1].to[0].namespaceSelector.matchLabels
