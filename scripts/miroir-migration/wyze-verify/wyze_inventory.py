"""Count metadata only. Do not expose file names, contents or exception details."""
import json
import os
import stat


def count(root):
    totals = dict(files=0, bytes=0, directories=0, skipped_system_dirs=0)
    device = os.stat(root).st_dev

    def visit(directory):
        with os.scandir(directory) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if info.st_dev != device:
                    raise ValueError
                if stat.S_ISDIR(info.st_mode):
                    if directory == root and entry.name == "lost+found" and info.st_uid == 0:
                        totals["skipped_system_dirs"] += 1
                        continue
                    totals["directories"] += 1
                    visit(entry.path)
                elif stat.S_ISREG(info.st_mode):
                    if not os.access(entry.path, os.R_OK, follow_symlinks=False):
                        raise PermissionError
                    totals["files"] += 1
                    totals["bytes"] += info.st_size
                else:
                    raise ValueError

    visit(root)
    return totals


def check():
    roots = {"clone": "/clone", "recovered": "/recovered"}
    try:
        for path in roots.values():
            if not os.path.ismount(path) or not os.statvfs(path).f_flag & os.ST_RDONLY:
                raise ValueError
        if os.stat("/clone").st_dev == os.stat("/recovered").st_dev:
            raise ValueError
        results = {key: count(path) for key, path in roots.items()}
    except Exception:
        print("Inventory incomplete. Check mount isolation, access and entry types.")
        return 2
    print(json.dumps(results))
    return int(any(row["files"] or row["directories"] for row in results.values()))


if __name__ == "__main__":
    raise SystemExit(check())
