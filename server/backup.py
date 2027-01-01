"""Copies the whole database to one file, and back.

    python backup.py save                  writes finch-<date>.tar.gz to /backups
    python backup.py restore FILE          into an empty database

finch has to be stopped meanwhile: then nothing can change halfway through the
copy. Both refuse if it isn't. In Docker, run them as compose.yaml says.

A backup holds everything, so keep it as safe as the database. Purging a record
doesn't remove it from backups made before.
"""

from __future__ import annotations

import argparse
import gzip
import os
import re
import shutil
import sys
import tarfile
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import finch_engine

# The engine's own files. Nothing else is saved, or taken from a backup.
DATA_FILE = re.compile(r"\d{6,20}\.(manifest|sst|wal)")


class BackupError(Exception):
    pass


def data_files(folder: Path) -> list[Path]:
    return sorted(f for f in folder.iterdir() if DATA_FILE.fullmatch(f.name))


def give_to_owner(folder: Path, *files: Path) -> None:
    """In Docker this runs as root, so that it can write to a folder of the
    user's. What it makes must still belong to whoever owns the folder."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        owner = folder.stat()
        for file in files:
            os.chown(file, owner.st_uid, owner.st_gid)


def sync(path: Path) -> None:
    with open(path, "rb+") as file:
        os.fsync(file.fileno())


@contextmanager
def open_backup(path: Path):
    """The backup as a tar file. Leaving it checks every byte that was read.

    gzip's checksum is at the very end, past where tar stops reading, so the
    rest has to be read too or damage would go unnoticed.
    """
    with gzip.open(path) as unzipped:
        with tarfile.open(fileobj=unzipped, mode="r:") as tar:
            yield tar
        while unzipped.read(1024 * 1024):
            pass


def save(data: Path, backups: Path) -> Path:
    if not data.is_dir() or not any(f.suffix == ".manifest" for f in data_files(data)):
        raise BackupError(f"there is no database in {data}")
    backups.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("finch-%Y-%m-%d-%H%M%S.tar.gz")
    backup, unfinished = backups / name, backups / (name + ".unfinished")
    if backup.exists():
        raise BackupError(f"{backup} already exists")
    try:
        with finch_engine.FolderLock(data):
            files = data_files(data)
            with tarfile.open(unfinished, "x:gz", compresslevel=6) as tar:
                for file in files:
                    tar.add(file, arcname=file.name)
        with open_backup(unfinished) as tar:
            if [member.name for member in tar] != [file.name for file in files]:
                raise BackupError("the backup doesn't match the database")
        sync(unfinished)
        unfinished.chmod(0o600)
        give_to_owner(backups, unfinished)
        unfinished.replace(backup)
    finally:
        unfinished.unlink(missing_ok=True)
    return backup


def restore(data: Path, backup: Path) -> None:
    if not backup.is_file():
        raise BackupError(f"there is no backup at {backup}")
    data.mkdir(parents=True, exist_ok=True)
    unpacked = data / ".restoring"
    with finch_engine.FolderLock(data):
        give_to_owner(data, data / "LOCK")
        if data_files(data):
            raise BackupError(f"there is already a database in {data}. Restoring would replace "
                              "it, so remove it yourself first if that is what you want")
        shutil.rmtree(unpacked, ignore_errors=True)  # Left by one that was cut off.
        unpacked.mkdir()
        try:
            unpack(backup, unpacked)
            # The manifest goes last: until it is there, this is no database.
            for file in sorted(data_files(unpacked), key=lambda f: f.suffix == ".manifest"):
                file.replace(data / file.name)
        except BaseException:
            remove_data(data)
            raise
        finally:
            shutil.rmtree(unpacked, ignore_errors=True)
    try:
        # The engine checks the files as it opens them.
        finch_engine.Database(data).close()
    except finch_engine.EngineError as error:
        remove_data(data)
        raise BackupError(f"the backup is damaged: {error}") from None
    give_to_owner(data, *data_files(data))


def unpack(backup: Path, folder: Path) -> None:
    try:
        with open_backup(backup) as tar:
            for member in tar:
                # Names are checked, so nothing can land outside the folder.
                if not member.isfile() or not DATA_FILE.fullmatch(member.name):
                    raise BackupError(f"not a finch backup: it holds {member.name!r}")
                with open(folder / member.name, "xb") as file:
                    shutil.copyfileobj(tar.extractfile(member), file)
                    file.flush()
                    os.fsync(file.fileno())
    except (tarfile.TarError, EOFError, zlib.error, OSError) as error:
        raise BackupError(f"can't read the backup: {error}") from None
    if not any(f.suffix == ".manifest" for f in data_files(folder)):
        raise BackupError("not a finch backup: it holds no database")


def remove_data(folder: Path) -> None:
    for file in data_files(folder):
        file.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=os.environ.get("FINCH_DATA", "finch-data"),
                        help="the database folder (default: $FINCH_DATA or ./finch-data)")
    parser.add_argument("--backups", type=Path, default="/backups",
                        help="the folder for backups (default: %(default)s)")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("save", help="copy the database to a new backup")
    actions.add_parser("restore", help="make an empty database from a backup").add_argument(
        "file", help="the backup's name in the backups folder")
    args = parser.parse_args()
    try:
        if args.action == "save":
            backup = save(args.data, args.backups)
            print(f"saved {backup.name} ({backup.stat().st_size:,} bytes)")
        else:
            restore(args.data, args.backups / args.file)
            print(f"restored {args.file}")
    except (BackupError, finch_engine.EngineError, OSError) as error:
        sys.exit(f"backup: {error}")


if __name__ == "__main__":
    main()
