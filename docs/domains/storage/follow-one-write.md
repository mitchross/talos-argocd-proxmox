# Where does a bookmark go when a pod moves?

Karakeep can restart on another machine and still find its data. Kubernetes reconnects the new pod to the same volume. Moving the pod does not copy the files.

## Follow one file to disk

Imagine Karakeep saves a page as `page.html`. A filesystem keeps track of the file's name, size and where its contents live. The key question is **which machine runs that filesystem?**

```mermaid
flowchart TB
    accTitle: Two ways to save page.html
    accDescr: NFS sends file operations to TrueNAS. With iSCSI the worker converts file operations to block writes before they cross the network.
    subgraph worker["Talos worker"]
      A["Save page.html via NFS"]
      B["Save page.html via iSCSI"] --> C["Worker filesystem"]
    end
    subgraph nas["TrueNAS"]
      D["ZFS dataset"] --> E["Pool disks"]
      F["ZFS volume (zvol)"] --> G["Pool disks"]
    end
    A -->|"Network · write bytes to a file"| D
    C -->|"Network · write numbered blocks"| F
```

| File storage over NFS | Block storage over iSCSI |
| --- | --- |
| The worker asks the server to open a file, then writes bytes at an offset. | The worker sees a virtual disk. Its filesystem translates the write into block addresses. |
| TrueNAS can list the files in the dataset. | TrueNAS sees a range of blocks inside a ZFS volume, called a zvol. |
| Several workers can share the directory. | An ordinary ext4 filesystem needs a single writing host. |

Both paths eventually write blocks. Here is a simplified view of one filesystem. The file starts in block 41 and continues in block 43.

```mermaid
flowchart TB
    accTitle: A file can occupy separated blocks
    accDescr: The filesystem maps the first part of page.html to block 41 and the second to block 43. Block 42 belongs to another file.
    M["Filesystem map for page.html"]
    M -->|"First part"| A["41 · page.html"]
    O["Another file"] --> B["42 · photo.jpg"]
    M -->|"Second part"| C["43 · page.html"]
    classDef page fill:#cde8ff,stroke:#225783,color:#142e48
    class A,C page
```

These numbers are logical addresses. ZFS and the SSD can place the bytes elsewhere on physical media.

The [TrueNAS CSI driver](https://www.truenas.com/docs/solutions/integrations/csidriver/) supports both paths. This repo configures `truenas-nfs`. The iSCSI example shows an alternative. Karakeep uses Longhorn.

## How does Karakeep get a disk?

The [Karakeep claim](https://github.com/mitchross/talos-argocd-proxmox/blob/main/my-apps/knowledge/karakeep/karakeep/pvc-data.yaml) requests three things.

| Field | Meaning |
| --- | --- |
| `storage: 10Gi` | Give the app 10 GiB of usable volume space. |
| `storageClassName: longhorn` | Use the Longhorn provisioning rules. |
| `ReadWriteOnce` | One node can mount the volume for writing. Several pods on that node may share it. |

A **persistent volume claim (PVC)** is the request. Kubernetes binds it to a **persistent volume (PV)** that identifies the storage. The Container Storage Interface (CSI) lets Kubernetes ask a driver to create and mount it.

```mermaid
flowchart TB
    accTitle: Provision a volume once and write many times
    accDescr: Kubernetes uses CSI to prepare a volume. After mounting, the pod writes through the filesystem and Longhorn engine to two replicas.
    K["Kubernetes and CSI"] -.->|"Prepare and mount"| F["Mounted filesystem"]
    A["Karakeep pod"] -->|"Save file"| F
    F --> E["Longhorn volume engine"]
    E --> R["Replica on node A"]
    E --> S["Replica on node B"]
```

The engine sends writes to both healthy replicas. Two copies of a 10 GiB volume still give the app 10 GiB. CSI coordinates setup. File contents do not pass through the Kubernetes API.

If the pod moves, Kubernetes must first ensure the old writer has stopped. The new node can then mount the volume. A replica can stay on a different node.

## What would change with Miroir?

Longhorn is the default. The [Piraeus pilot](https://github.com/mitchross/talos-argocd-proxmox/tree/main/infrastructure/storage/piraeus-datastore) describes two HP workers with one 800 GB S3700 each. The [Miroir rollout](miroir-pilot.md) targets the same hardware. LINSTOR still owns both drives.

```mermaid
flowchart TB
    accTitle: Two managers can use the same replication technology
    accDescr: Piraeus operates LINSTOR. Miroir uses its own agents. Either can configure DRBD to replicate writes between separate HP workers.
    P["Piraeus"] --> L["LINSTOR controller and satellites"]
    M["Miroir"] --> N["Miroir controller and agents"]
    L -.->|"Configure"| D["DRBD in the Linux kernel"]
    N -.->|"Alternative manager"| D
    D --> A["Gen12 · LVM thin volume"]
    D --> B["Gen13 · LVM thin volume"]
```

Choose one manager for each pool. **LVM Thin** allocates space as blocks get written. **DRBD** copies blocks between machines. With both replicas healthy, protocol C waits for both disks to complete the write. A slow network can delay the app.

A diskless client can use the volume over the network without keeping a local copy. A separate diskless voter can help decide which side may write after a network split.

TrueNAS CSI can also provide a disk directly to an app. Neither manager automatically turns a TrueNAS claim into a replica. Two virtual disks on the same NAS would still depend on that one server.

## What survives a failure?

| Event | What happens |
| --- | --- |
| One HP loses contact with the others | With majority quorum and an independent third vote, the isolated minority loses write access. The surviving side needs current data and a safe writer. |
| Someone deletes the bookmark | Replication copies the deletion too. Recover from an earlier snapshot or backup. |
| The cluster and its disks are lost | Local snapshots disappear with the disks. Recovery needs a backup stored elsewhere. |

For protected Karakeep data, kopiur creates a CSI snapshot and reads it through a temporary volume. A mover saves the data to a Kopia repository on RustFS. When the claim is recreated, kopiur can restore the data before the claim binds.

**Quick check.** The new pod starts with an empty volume. Does that prove there was no backup? No. A missing backup match can let a claim bind empty. Check the [restore guide](kopiur-backup-architecture.md) before writing new data.

Next, [choose a StorageClass](storage-tiers.md) or [trace a replica to a physical disk](disk-map.md).
