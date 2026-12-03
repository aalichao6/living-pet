"""Check the actual Windows file handle before consuming metadata or bytes."""

from __future__ import annotations

import ctypes
from ctypes import wintypes as win
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4


class UnsafePath(OSError):
    """The target is not an ordinary local file or directory at that path."""


READ = 0x80000000
APPEND = 0x0004
ATTRIBUTES = 0x0080
SHARE_READ = 0x0001
SHARE_WRITE = 0x0002
SHARE_DELETE = 0x0004
OPEN_EXISTING = 3
OPEN_ALWAYS = 4
_CREATE_NEW = 1
_WRITE = 0x40000000
_DELETE = 0x00010000
_DIRECTORY = 0x0010
_REPARSE_POINT = 0x0400
_OPEN_REPARSE_POINT = 0x00200000
_BACKUP_SEMANTICS = 0x02000000
_WRITE_THROUGH = 0x80000000
_DISK = 1
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class FileInfo(ctypes.Structure):
    _fields_ = [
        ("attributes", win.DWORD),
        ("created", win.FILETIME),
        ("accessed", win.FILETIME),
        ("modified", win.FILETIME),
        ("volume", win.DWORD),
        ("size_hi", win.DWORD),
        ("size_lo", win.DWORD),
        ("links", win.DWORD),
        ("index_hi", win.DWORD),
        ("index_lo", win.DWORD),
    ]

    @property
    def size(self) -> int:
        return (self.size_hi << 32) | self.size_lo

    @property
    def is_directory(self) -> bool:
        return bool(self.attributes & _DIRECTORY)

    @property
    def identity(self) -> tuple[int, int, int, int, int]:
        return (self.volume, self.index_hi, self.index_lo, self.created.dwHighDateTime,
                self.created.dwLowDateTime)


class _RenameInfo(ctypes.Structure):
    _fields_ = [("flags", win.DWORD), ("root", win.HANDLE), ("length", win.DWORD), ("name", win.WCHAR * 1)]


_kernel = ctypes.WinDLL("kernel32", use_last_error=True)


def _api(name, result, *args):
    function = getattr(_kernel, name)
    function.argtypes = args
    function.restype = result
    return function


_create = _api(
    "CreateFileW", win.HANDLE, win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID,
    win.DWORD, win.DWORD, win.HANDLE,
)
_close = _api("CloseHandle", win.BOOL, win.HANDLE)
_file_type = _api("GetFileType", win.DWORD, win.HANDLE)
_info = _api("GetFileInformationByHandle", win.BOOL, win.HANDLE, ctypes.POINTER(FileInfo))
_final_path = _api("GetFinalPathNameByHandleW", win.DWORD, win.HANDLE, win.LPWSTR, win.DWORD, win.DWORD)
_read = _api("ReadFile", win.BOOL, win.HANDLE, win.LPVOID, win.DWORD, ctypes.POINTER(win.DWORD), win.LPVOID)
_write = _api("WriteFile", win.BOOL, win.HANDLE, win.LPCVOID, win.DWORD, ctypes.POINTER(win.DWORD), win.LPVOID)
_flush = _api("FlushFileBuffers", win.BOOL, win.HANDLE)
_set_info = _api("SetFileInformationByHandle", win.BOOL, win.HANDLE, ctypes.c_int, win.LPVOID, win.DWORD)


def native_path(path: Path) -> str:
    # Callers have already validated the drive and every path component.
    return "\\\\?\\" + str(path)


class OpenFile:
    def __init__(self, handle: int):
        self.handle = handle

    def stat(self) -> FileInfo:
        details = FileInfo()
        if not _info(self.handle, ctypes.byref(details)):
            raise ctypes.WinError(ctypes.get_last_error())
        return details

    def resolve(self) -> Path:
        length = _final_path(self.handle, None, 0, 0)
        if not length:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_unicode_buffer(length)
        count = _final_path(self.handle, buffer, length, 0)
        if not 0 < count < length:
            raise UnsafePath()
        path = buffer.value
        if not path.startswith("\\\\?\\") or path.startswith("\\\\?\\UNC\\"):
            raise UnsafePath()
        return Path(path[4:])

    def read(self, size: int) -> bytes:
        buffer = ctypes.create_string_buffer(size)
        count = win.DWORD()
        if not _read(self.handle, buffer, size, ctypes.byref(count), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.raw[:count.value]

    def append(self, data: bytes) -> int:
        count = win.DWORD()
        if not _write(self.handle, data, len(data), ctypes.byref(count), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return count.value

    def flush(self) -> None:
        if not _flush(self.handle):
            raise ctypes.WinError(ctypes.get_last_error())

    def publish(self, destination: Path, replace: bool) -> None:
        # FileRenameInfoEx allows replacing a file while retaining a read
        # handle on the previous version. The temporary file is handle-bound.
        name = native_path(destination).encode("utf-16-le")
        offset = _RenameInfo.name.offset
        buffer = ctypes.create_string_buffer(max(ctypes.sizeof(_RenameInfo), offset + len(name) + 2))
        info = _RenameInfo.from_buffer(buffer)
        info.flags = 3 if replace else 0  # REPLACE_IF_EXISTS | POSIX_SEMANTICS
        info.length = len(name)
        ctypes.memmove(ctypes.addressof(buffer) + offset, name, len(name))
        if not _set_info(self.handle, 22, buffer, len(buffer)):  # FileRenameInfoEx
            raise ctypes.WinError(ctypes.get_last_error())

    def discard_staging_file(self) -> None:
        delete = win.BOOL(True)
        if not _set_info(self.handle, 4, ctypes.byref(delete), ctypes.sizeof(delete)):  # FileDispositionInfo
            raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def open_checked(
    path: Path, *, directory: bool | None = None, access: int = ATTRIBUTES,
    share: int = SHARE_READ, mode: int = OPEN_EXISTING,
):
    flags = _OPEN_REPARSE_POINT | _BACKUP_SEMANTICS
    if access & APPEND:
        flags |= _WRITE_THROUGH
    handle = _create(native_path(path), access, share, None, mode, flags, None)
    if handle in (None, _INVALID_HANDLE):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        opened = OpenFile(handle)
        details = opened.stat()
        if _file_type(handle) != _DISK or details.attributes & _REPARSE_POINT:
            raise UnsafePath()
        if directory is not None and details.is_directory != directory:
            raise NotADirectoryError() if directory else IsADirectoryError()
        if not details.is_directory and details.links != 1:
            raise UnsafePath()
        # Reject aliases as well as escapes. All ancestor directory handles stay
        # open without delete sharing for the duration of the operation.
        if opened.resolve() != path:
            raise UnsafePath()
        yield opened
    finally:
        _close(handle)


@contextmanager
def guard_directory(path: Path):
    with ExitStack() as stack:
        for component in [*reversed(path.parents), path]:
            stack.enter_context(open_checked(
                component, directory=True, access=READ, share=SHARE_READ | SHARE_WRITE,
            ))
        yield


@contextmanager
def stage_file(path: Path, data: bytes):
    temporary = path.with_name(f".workspace-write-{uuid4().hex}.tmp")
    with open_checked(temporary, directory=False, access=_WRITE | _DELETE, share=0, mode=_CREATE_NEW) as staged:
        committed = False
        try:
            if data and staged.append(data) != len(data):
                raise OSError("Short write to temporary file")
            staged.flush()

            def commit(*, replace: bool) -> None:
                nonlocal committed
                staged.publish(path, replace)
                committed = True

            yield staged, commit
        finally:
            if not committed:
                staged.discard_staging_file()
