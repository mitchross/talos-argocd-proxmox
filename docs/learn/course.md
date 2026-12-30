# How Karakeep gets its data back { #course-how-your-data-survives-a-cluster-wipe }

You saved a bookmark in Karakeep. Will it return after a rebuild? Follow one volume through nine lessons without cluster access.

![The latest successful backup contains the earlier writes. Later writes are absent after recovery.](../assets/figures/timing.svg)
![After a successful restore, check the pod, then read familiar application data. A running container alone cannot confirm the contents.](../assets/figures/verify.svg)

[:octicons-arrow-right-24: Start the course](backups-course/index.html){ .md-button .md-button--primary }

Each lesson pairs a question with a diagram or a short file excerpt.
Select **Continue** or use the arrow keys. Your browser remembers the lesson if local storage is available.
With JavaScript off, read all nine lessons on one page.

[Try the restore simulator](../kopiur-playground.md) to see what happens when the backup server goes offline.

!!! note "Where to go after the course"
    The course is an introduction. For the full reference, read
    [kopiur backup architecture](../domains/storage/kopiur-backup-architecture.md) and
    [storage architecture](../storage-architecture.md).
