# Shared Anubis Component

This Kustomize Component (`kind: Component`) provides the Anubis proof-of-work gate (`Deployment`, `Service`, `VerticalPodAutoscaler`, `PodMonitor`, `ExternalSecret/anubis-key`, `ExternalSecret/anubis-policy`, and the hashed `anubis-policy-template` ConfigMap).

## Required per-app patch

Every consuming app must set `namespace:` in its `kustomization.yaml`, include `../../common/anubis` under `components:`, and apply an `anubis-patch.yaml` that replaces all `REPLACE_ME` placeholders (`TARGET`, `REDIRECT_DOMAINS`, and `anubis-key` property). Cluster CI fails if any non-Component kustomization renders `REPLACE_ME`.

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: anubis
spec:
  template:
    spec:
      containers:
        - name: anubis
          env:
            - name: TARGET
              value: "http://<app-service>:8080"
            - name: REDIRECT_DOMAINS
              value: "<app>.vanillax.me"
---
apiVersion: external-secrets.io/v1
kind: ExternalSecret
metadata:
  name: anubis-key
spec:
  data:
    - secretKey: ED25519_PRIVATE_KEY_HEX
      remoteRef:
        key: anubis
        property: <app>_ed25519_key_hex
```

## Overriding `botPolicy.yaml` per app

Do not use an app-level `configMapGenerator` with `behavior: replace`: Kustomize runs app generators before loading `components:`, so `replace` fails. Instead, patch the `anubis-policy-template` ConfigMap directly in your app's `patches:` list so Kustomize preserves the hash suffix and `anubis-policy-revision` replacement:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: anubis-policy-template
data:
  botPolicy.yaml: |
    # app-specific policy contents
```

## Apps without a 1Password signing key

If an app (such as `kiwix`) does not store a fixed signing key in 1Password, delete `ExternalSecret/anubis-key` in its patch. `ED25519_PRIVATE_KEY_HEX` is marked `optional: true` on the Deployment, or you can remove the env var with a `$patch: delete` entry as well:

```yaml
apiVersion: external-secrets.io/v1
kind: ExternalSecret
metadata:
  name: anubis-key
$patch: delete
```

## Running more than one replica

The Component defaults to one replica with the per-pod `memory` store. More replicas need both:

1. A fixed signing key (the `anubis-key` ExternalSecret above), so every replica accepts every pass cookie.
2. A shared store, so a challenge issued by one replica can be solved on another. `redlib` is the reference: a memory-only Valkey in `my-apps/media/redlib/anubis-valkey/`, `store.backend: valkey` in its policy patch, a PDB and a zone spread.

Anubis pings the store at startup and exits if it is unreachable, so keep the Valkey on an earlier sync wave.
An app without a fixed key (such as `kiwix`) must stay at one replica.
