#!/usr/bin/env python3
"""Stage the Rubens firmware tree from repository files and stock partition links."""
import argparse
import hashlib
import lzma
import os
from pathlib import Path
import sys
import tarfile
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
NVDATA = Path("/mnt/rubens-nvdata/APCFG/APRDEB")
RUNTIME = Path("/run/rubens-nvdata")


def read_payload(source, name, origin):
    if not origin.endswith(".tar.xz"):
        return (HERE / source / name).read_bytes()

    with tarfile.open(HERE / source / origin, "r:xz") as archive:
        members = archive.getmembers()
        if len(members) != 1 or members[0].name != name or not members[0].isfile():
            raise ValueError(f"{origin} must contain only the regular file {name}")
        with archive.extractfile(members[0]) as firmware:
            return firmware.read()


def install(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    out = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with out:
            out.write(data)
            os.fchmod(out.fileno(), 0o644)
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)


def stage_links(dest):
    mediatek = dest / "mediatek/mt6895"
    mediatek.mkdir(parents=True, exist_ok=True)
    for name in ("WIFI", "WIFI_CUSTOM", "BT_Addr"):
        target = RUNTIME / name if name == "BT_Addr" else NVDATA / name
        link = mediatek / name
        if link.is_symlink():
            link.unlink()
        link.symlink_to(target)
    # firmware_class searches updates/ first. This directory contains links
    # only for missing factory files that the owner has explicitly provisioned.
    updates = dest / "updates/mediatek"
    updates.mkdir(parents=True, exist_ok=True)
    link = updates / "mt6895"
    if link.is_symlink():
        link.unlink()
    link.symlink_to(RUNTIME / "fallback")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True, metavar="DEST",
                        help="install the pinned repository files and the stock partition links below DEST")
    dest = parser.parse_args().stage

    inventory = [line.split() for line in (HERE / "inventory.tsv").read_text().splitlines()]
    payload = {}
    stock_links = {}
    for digest, source, name, origin in inventory:
        if source == "vcp":
            stock_links[name] = Path("/run/rubens-vcp.img")
        elif source == "vendor":
            stock_links[name] = Path("/run/rubens-vendor/firmware") / origin
        else:
            data = read_payload(source, name, origin)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"SHA-256 mismatch for {source}/{name}")
            payload[dest / name] = data
    licences = {
        "LICENCE.mali_csffw": (HERE / "linux-firmware/LICENCE.mali_csffw").read_bytes(),
        "LICENSE.wireless-regdb": (HERE / "wireless-regdb/LICENSE").read_bytes(),
    }
    # Verify the entire inventory before replacing any previously good file.
    for name, data in licences.items():
        install(dest / name, data)
    for path, data in payload.items():
        install(path, data)
    for name, target in stock_links.items():
        link = dest / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to(target)
    stage_links(dest)
    print(f"{len(payload)} firmware files staged")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, lzma.LZMAError, EOFError) as error:
        sys.exit(f"stage: {error}")
