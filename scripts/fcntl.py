import msvcrt
import time

LOCK_SH = 1
LOCK_EX = 2
LOCK_NB = 4
LOCK_UN = 8


def flock(f, op):
    fd = f.fileno()
    if op & LOCK_UN:
        try:
            f.seek(0)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    f.seek(0)
    if op & LOCK_NB:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return
    while True:
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            time.sleep(0.2)
