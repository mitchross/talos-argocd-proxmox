The volume is ReadWriteOnce, and a RollingUpdate with maxUnavailable 0 needs both pods on the disk at once, hence the Multi-Attach errors. Switch the strategy to Recreate so the old pod releases the disk first.

ANSWER: deployment/immich-ml:spec.strategy.type
