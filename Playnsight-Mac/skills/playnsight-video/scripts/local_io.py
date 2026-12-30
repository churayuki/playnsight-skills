"""Small OS boundary for Match Studio. Lock lifetime follows the open descriptor."""
from contextlib import contextmanager
import os
import stat


@contextmanager
def locked_file(path):
    with path.open('a+b') as lock:
        if os.name == 'nt':
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield


def open_receipt(path):
    if os.name != 'nt':
        return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    # Refuse reparse points, and check the opened file identity before reading.
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError('Unexpected file type')
    fd = os.open(path, os.O_RDONLY | os.O_BINARY)
    try:
        if not os.path.samestat(before, os.fstat(fd)):
            raise OSError('File changed')
    except OSError:
        os.close(fd)
        raise
    return fd
