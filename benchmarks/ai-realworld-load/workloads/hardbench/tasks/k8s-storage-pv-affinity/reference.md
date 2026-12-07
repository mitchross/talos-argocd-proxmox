The PV is a Proxmox disk pinned to zone pve-1 by its nodeAffinity, which cannot change without moving data. The new nodeSelector allows only worker-3, which is in pve-2, so the scheduler reports a volume node affinity conflict on the only matching node. The Multi-Attach errors came from deleting the old pod while its disk was still attached; they cleared after the detach, and Recreate would not help because the new pod still has nowhere to go. Fix the nodeSelector, for example back to gpu.present, which allows worker-1 in pve-1.

ANSWER: deployment/immich-ml:spec.template.spec.nodeSelector
