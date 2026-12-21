#!/usr/bin/env python3
"""C4 pipeline lock: one stage that writes c4/build/ at a time (design Q27; DaoPhang's M3 answer 5 and lock choice).

The lock is fcntl.flock on c4/build/.pipeline.lock (constants.LOCK_PATH). c4/build/ is the one folder every
pipeline container mounts read-write (the throwaway RENDER container and teras-c4), and a flock on it is seen
across containers (tested 2026-12-06: teras-c4 held it, a throwaway container was blocked). A waiting stage tries
for LOCK_WAIT_SECONDS, then gives up with exit 2 (could not run).

Two ways to use it:
    python3 c4/lock.py COMMAND [ARGS...]   hold the lock while COMMAND runs (c4/run.sh runs each writing stage
                                           this way, so CHECK + RENDER + PLAN form one locked unit); COMMAND gets
                                           C4_LOCK_HELD=1 in its environment; exit = COMMAND's exit, or 2 if busy
    take() / held()                        render.py and plan.py take the lock themselves, unless C4_LOCK_HELD=1
                                           says their parent already holds it
"""
import fcntl
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import constants as K                  # noqa: E402

PATH = os.path.join(REPO, K.LOCK_PATH)
BUSY = (f"another pipeline run holds {K.LOCK_PATH}; waited {K.LOCK_WAIT_SECONDS} s "
        f"(exit 2, could not run)")


def held():
    """True when a parent process (python3 c4/lock.py ...) already holds the lock for this stage."""
    return os.environ.get("C4_LOCK_HELD") == "1"


def take():
    """Take the lock, waiting up to K.LOCK_WAIT_SECONDS. Returns the open file (keep it open to hold the lock;
    close it to release), or None if another run still holds it."""
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    f = open(PATH, "a")
    deadline = time.monotonic() + K.LOCK_WAIT_SECONDS
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= deadline:
                f.close()
                return None
            time.sleep(0.2)


def main(argv):
    if not argv:
        print("usage: python3 c4/lock.py COMMAND [ARGS...]", file=sys.stderr)
        return 2
    lock = take()
    if lock is None:
        print(f"LOCK ERROR: {BUSY}")
        return 2
    try:
        return subprocess.run(argv, env=dict(os.environ, C4_LOCK_HELD="1")).returncode
    finally:
        lock.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
