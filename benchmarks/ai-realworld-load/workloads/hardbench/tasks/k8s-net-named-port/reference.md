The Service's port 80 targets the named port `http`. The deploy renamed the container port to `web`, so no pod exposes `http`. The new EndpointSlice for port 80 is empty (only the metrics slice has addresses) and Envoy answers 503 UH (no healthy upstream). The pods stay Ready because the probe moved to the port number in the same commit. The ingress `{}` policy allows everything, so it is not the cause.

ANSWER: deployment/storefront:spec.template.spec.containers[0].ports[0].name
