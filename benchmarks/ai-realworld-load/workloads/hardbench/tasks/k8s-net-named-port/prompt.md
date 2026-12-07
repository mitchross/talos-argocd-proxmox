# Kubernetes: storefront returns 503 after a deploy

Twenty minutes after commit `9e1c4b7` rolled out, every request to `shop.example.com` gets `503` from the
Envoy gateway, although all three storefront pods are Running and Ready and answer locally. You get the
deploy's diff, the Service, HTTPRoute and NetworkPolicy, and the live state.

Find the **single field changed by that deploy** that causes the 503s.

Answer as `<kind>/<name>:<field path>` in lowercase, where `kind` is the object's `kind`, `name` its
`metadata.name`, and the field path is dotted from the object root with zero-based list indexes, for example
`deployment/web:spec.template.spec.containers[0].image`.
