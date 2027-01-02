"""Three disposable kernels on one private in-process Ethernet switch."""

import asyncio
import os
import re
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


async def main():
    ports = set()

    async def forward(reader, writer):
        ports.add(writer)
        try:
            while True:
                header = await reader.readexactly(4)
                packet = await reader.readexactly(struct.unpack(">I", header)[0])
                for other in ports - {writer}:
                    other.write(header + packet)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            ports.discard(writer)
            writer.close()

    server = await asyncio.start_server(forward, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    guests = [None] * 3
    layout = "three" if "--three" in sys.argv else "witness"

    async def read(i, marker="SUCCESS"):
        output = []
        while True:
            line = await asyncio.wait_for(guests[i].stdout.readline(), 35)
            if not line:
                raise RuntimeError("guest exited")
            line = line.decode(errors="replace").strip()
            print(i + 1, line, flush=True)
            if line == marker:
                return re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(output))
            if line == "ERROR":
                raise RuntimeError("guest command failed")
            output.append(line)

    async def run(i, command):
        guests[i].stdin.write((command + "\n").encode())
        return await read(i)

    with TemporaryDirectory() as tmp:
        try:

            async def boot(i, fresh="yes"):
                disk = Path(tmp) / str(i)
                if fresh == "yes":
                    with disk.open("xb") as f:
                        f.truncate(128 << 20)
                guests[i - 1] = await asyncio.create_subprocess_exec(
                    "qemu-system-x86_64",
                    "-enable-kvm",
                    "-cpu",
                    "host",
                    "-m",
                    "512",
                    "-no-reboot",
                    "-display",
                    "none",
                    "-serial",
                    "stdio",
                    "-monitor",
                    "none",
                    "-kernel",
                    os.getenv("VMLINUX") or f"/lib/modules/{os.environ['KERNEL']}/vmlinuz",
                    "-initrd",
                    sys.argv[1],
                    "-append",
                    f"console=ttyS0 quiet panic=1 id={i} fresh={fresh} layout={layout}",
                    "-drive",
                    f"file={disk},format=raw,if=virtio",
                    "-netdev",
                    f"socket,id=lan,connect=127.0.0.1:{port}",
                    "-device",
                    f"virtio-net-pci,netdev=lan,mac=52:54:00:00:00:0{i}",
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                )

            for i in (3, 2, 1) if "--reverse" in sys.argv else (1, 2, 3):
                await boot(i)
            await asyncio.gather(*(read(i, "READY") for i in range(3)))
            await asyncio.sleep(4)
            await run(0, "drbdsetup status --verbose")
            await run(0, "drbdadm new-current-uuid --clear-bitmap lab")
            await asyncio.sleep(2)

            async def healthy():
                for attempt in range(120):
                    if attempt in (12, 119):
                        for i in range(3):
                            await run(i, "drbdsetup status --verbose; dmesg | tail -45")
                    status = await run(2, "drbdsetup status --verbose")
                    if (
                        status.count("peer-disk:UpToDate") == 2
                        and status.count("connection:Connected") == 2
                        and status.count("role:Secondary") == 3
                        and "quorum:yes" in status
                    ):
                        local = [
                            await run(i, "drbdsetup status --verbose") for i in (0, 1)
                        ]
                        if all(
                            " disk:UpToDate" in state
                            and "quorum:yes" in state
                            and state.count("replication:Established") == 2
                            for state in local
                        ):
                            return
                    await asyncio.sleep(0.5)
                raise RuntimeError("missing healthy connected copies")

            await healthy()
            await run(0, "dd if=/dev/urandom of=/dev/drbd0 bs=4096 count=32 conv=fsync")
            await asyncio.sleep(1)
            checksum = "dd if=/dev/drbd0 of=/tmp/sample bs=131072 count=1 iflag=direct; test $(wc -c </tmp/sample) = 131072; sha256sum /tmp/sample"
            expected = re.search(
                r"^[0-9a-f]{64}", await run(0, checksum), re.MULTILINE
            )[0]
            await healthy()
            for _ in range(2):
                await run(
                    2,
                    "exec 3<>/dev/drbd0; dd bs=4096 count=1 iflag=direct <&3 >/dev/null; exec 3<&-",
                )
                await healthy()
            await run(2, "drbdsetup disconnect lab 1; drbdsetup disconnect lab 0")
            await run(2, "drbdsetup connect lab 0; drbdsetup connect lab 1")
            await healthy()
            try:
                actual = await run(2, checksum)
            except RuntimeError:
                actual = ""
            await asyncio.sleep(1)
            for i in range(3):
                await run(
                    i,
                    "drbdsetup status --verbose; dmesg | grep -E 'gen-obligation|Outdated|auto-promote' | tail -20 || true",
                )
            await healthy()
            for i in [0, 1]:
                if expected not in await run(i, checksum):
                    raise RuntimeError("replica mismatch")
            if expected not in actual:
                raise RuntimeError("diskless read mismatch")
            print("PASS regression", expected, flush=True)
            # Keep n1 and the witness connected. Update n1 while n2 is stale.
            await run(1, "drbdsetup disconnect lab 2; drbdsetup disconnect lab 0")
            status = await run(0, "drbdsetup status --verbose")
            if "quorum:yes" not in status:
                raise RuntimeError("no quorum with witness")
            await run(0, "dd if=/dev/urandom of=/dev/drbd0 bs=4096 count=32 conv=fsync")
            updated = re.search(r"^[0-9a-f]{64}", await run(0, checksum), re.MULTILINE)[
                0
            ]
            if updated == expected:
                raise RuntimeError("degraded write did not change data")
            await run(1, "drbdsetup connect lab 0; drbdsetup connect lab 2")
            await healthy()
            for i in [1, 2]:
                if updated not in await run(i, checksum):
                    raise RuntimeError("stale data after resync")
            print("PASS rejoin", updated)
            for i in (3, 2):
                guest = guests[i - 1]
                guest.kill()
                await guest.wait()
                await asyncio.sleep(3)
                if updated not in await run(0, checksum):
                    raise RuntimeError("data unavailable during restart")
                await boot(i, "no")
                await read(i - 1, "READY")
                await healthy()
                if updated not in await run(i - 1, checksum):
                    raise RuntimeError("data mismatch after restart")
                print("PASS restart", i)
            guests[1].kill()
            await guests[1].wait()
            (Path(tmp) / "2").rename(Path(tmp) / "removed")
            await boot(2)
            await read(1, "READY")
            await healthy()
            if updated not in await run(1, checksum):
                raise RuntimeError("replacement did not sync")
            print("PASS replacement")
        finally:
            server.close()
            for guest in guests:
                if guest is None:
                    continue
                if guest.returncode is None:
                    guest.kill()
                await guest.wait()


if __name__ == "__main__":
    asyncio.run(main())
