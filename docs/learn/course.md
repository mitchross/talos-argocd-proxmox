# Course: how your data survives a cluster wipe

Follow Karakeep through a cluster wipe and a rebuild. The simulation runs in your browser.
You need no Kubernetes experience or cluster access.

![The latest successful backup contains the earlier writes. Later writes are absent after recovery.](../assets/figures/timing.svg)
![After a successful restore, check the pod, then read familiar application data. A running container alone cannot confirm the contents.](../assets/figures/verify.svg)

[:octicons-arrow-right-24: Start the course](backups-course/index.html){ .md-button .md-button--primary }

Nine lessons take about 14 minutes. The course saves your progress.
Trace the `dataSourceRef` field in a real volume claim to see why the app waits for its data.

!!! tip "How it works"
    The instructions are on the left, and the real file is on the right. Select
    **Continue** or press the arrow keys to move through a lesson. The diagrams
    animate without input. Nothing you do in the course changes the cluster.

!!! note "Where to go after the course"
    The course is an introduction. For the full reference, read
    [kopiur backup architecture](../domains/storage/kopiur-backup-architecture.md) and
    [storage architecture](../storage-architecture.md).
