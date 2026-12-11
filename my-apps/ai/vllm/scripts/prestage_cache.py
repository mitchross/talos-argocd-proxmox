#!/usr/bin/env python3
"""Run model_cache.py, flushing written files to disk and dropping their page cache every 256 MiB."""
import os
import sys
import types

sys.path.insert(0, os.environ.get('MODEL_CACHE_DIR', '/opt/repo-scripts'))
import model_cache  # noqa: E402

FLUSH_BYTES = 256 * 1024 * 1024
CHUNK = 8 * 1024 * 1024


def drop_cache(stream, source_fd=None):
    stream.flush()
    os.fsync(stream.fileno())
    os.posix_fadvise(stream.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    if source_fd is not None:
        os.posix_fadvise(source_fd, 0, 0, os.POSIX_FADV_DONTNEED)


def copyfileobj(source, stream, length=CHUNK, source_fd=None):
    unflushed = 0
    while chunk := source.read(length):
        stream.write(chunk)
        unflushed += len(chunk)
        if unflushed >= FLUSH_BYTES:
            drop_cache(stream, source_fd)
            unflushed = 0
    drop_cache(stream, source_fd)


def copyfile(src, dst):
    with open(src, 'rb') as source, open(dst, 'wb') as stream:
        copyfileobj(source, stream, source_fd=source.fileno())
    return dst


# model_cache uses only these two shutil calls; NFS dirty pages otherwise fill a 1 GiB cgroup (OOMKilled).
model_cache.shutil = types.SimpleNamespace(copyfileobj=copyfileobj, copyfile=copyfile)

if __name__ == '__main__':
    model_cache.main()
