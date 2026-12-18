"""Kill the engine at random moments and check that nothing saved is lost.

Each round starts a program that saves numbered batches and reports each one
once the engine says it is saved. The program is killed without warning, then
the database is reopened and checked. Rounds share one database, so later ones
also start from whatever earlier crashes left behind.

The worker flushes every dozen or so batches, so many kills land part way
through a flush. A kill after opening that leaves more than one log behind is
counted as one of those: a flush deletes the old log only at its very end.
(Opening also briefly leaves two, which is why kills during startup aren't
counted.)

This covers the engine being killed, not power cuts: the operating system
survives, and still writes out everything it was given.

Usage: crash_test.py <crash_worker program> [seed]
"""

import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

ROUNDS = {"sync": 40, "nosync": 20}


def complete_lines(output):
    """Split output into lines, without a last line cut short by the kill."""
    return output.decode().split("\n")[:-1]


def write_and_kill(worker, folder, mode, wait_until_open):
    """Return the last batch reported as saved, or 0 if there were none."""
    process = subprocess.Popen(
        [worker, "write", folder, mode], stdout=subprocess.PIPE
    )
    # Half the rounds wait, so batches are sure to be saved. The others can be
    # killed during startup, while the previous crash is being recovered from.
    output = process.stdout.readline() if wait_until_open else b""
    time.sleep(random.uniform(0, 0.05))
    process.kill()
    output += process.stdout.read()
    process.wait()

    lines = [line.strip() for line in complete_lines(output)]
    errors = [line for line in lines if line.startswith("error")]
    if errors:
        raise AssertionError(f"while saving: {errors[0]}")
    reported = [int(line) for line in lines if line != "opened"]
    return reported[-1] if reported else 0


def count_files(folder, extension):
    return sum(name.endswith(extension) for name in os.listdir(folder))


def check(worker, folder):
    """Check the database and return the last batch in it."""
    result = subprocess.run(
        [worker, "check", folder], capture_output=True, text=True, timeout=60
    )
    if result.returncode != 0:
        raise AssertionError(f"after restart: {result.stdout}{result.stderr}")
    return int(result.stdout)


def run(worker, folder, mode):
    last = 0
    during_flush = 0
    for number in range(ROUNDS[mode]):
        wait_until_open = number % 2 == 0
        reported = write_and_kill(worker, folder, mode, wait_until_open)
        if wait_until_open and count_files(folder, ".wal") > 1:
            during_flush += 1
        must_have = max(last, reported)
        last = check(worker, folder)
        if last < must_have:
            raise AssertionError(
                f"round {number}: batch {must_have} was saved, "
                f"but only {last} came back"
            )
        # The kill can land after a save but before its report, so there may be
        # one extra batch. Never more.
        if last > must_have + 1:
            raise AssertionError(
                f"round {number}: found batch {last}, "
                f"but only {must_have} could exist"
            )
    if last == 0:
        raise AssertionError("no batches were saved, so nothing was tested")
    if during_flush == 0:
        raise AssertionError("no kill landed during a flush")
    print(
        f"{mode}: {ROUNDS[mode]} kills ({during_flush} during a flush), "
        f"{last} batches in {count_files(folder, '.sst')} tables, none lost"
    )


def main():
    worker = sys.argv[1]
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else random.randrange(10**6)
    random.seed(seed)
    print(f"seed {seed}")
    for mode in ROUNDS:
        folder = tempfile.mkdtemp(prefix=f"lsm_crash_{mode}_")
        try:
            run(worker, folder, mode)
        except AssertionError as error:
            sys.exit(f"FAILED ({mode}) {error}\nDatabase kept in {folder}")
        shutil.rmtree(folder)


if __name__ == "__main__":
    main()
