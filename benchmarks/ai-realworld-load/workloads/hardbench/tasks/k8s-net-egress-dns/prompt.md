# Kubernetes: the api pods crash-loop in namespace `shop`

After this morning's rollout the `api` pods in namespace `shop` crash-loop; `web` in the same namespace is fine.
The cluster uses Cilium. You get every NetworkPolicy in the namespace, namespace and pod listings, `describe`
and logs of one api pod, and Hubble flows from the last three minutes.

Find the **single field** whose value causes the crash loop: the field you would change to fix it.

Answer as `<kind>/<name>:<field path>` in lowercase, where `kind` is the object's `kind`, `name` its
`metadata.name`, and the field path is dotted from the object root with zero-based list indexes, for example
`deployment/web:spec.template.spec.containers[0].image`. Name the deepest field that holds the wrong value
(a map field such as `matchLabels` counts as one value).
