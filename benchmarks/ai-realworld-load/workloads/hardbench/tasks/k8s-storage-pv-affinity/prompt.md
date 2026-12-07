# Kubernetes: immich-ml rollout stuck with a Pending pod

Commit `51ad0e2` was meant to move immich's machine-learning pod to the RTX 3090 for a bigger model. Half an
hour later the new pod is still Pending, the old one keeps serving, and an operator who deleted the old pod
"to free the disk" ran into Multi-Attach errors. The model cache volume must keep its data (re-downloading takes
hours). You get the deploy's diff, the PVC, PV and StorageClass, nodes, pods and events.

Find the **root cause** and answer with the **single field you would change to get the new pod scheduled and
running without moving or recreating the volume**.

Answer as `<kind>/<name>:<field path>` in lowercase, where `kind` is the object's `kind`, `name` its
`metadata.name`, and the field path is dotted from the object root with zero-based list indexes, for example
`deployment/web:spec.template.spec.containers[0].image`.
