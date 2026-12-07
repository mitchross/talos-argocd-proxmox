The NetworkPolicy uses an empty ingress rule `{}` on every pod, which is a permissive catch-all, and Envoy's traffic is being mishandled by it.

ANSWER: networkpolicy/storefront-allow-gateway:spec.ingress[0]
