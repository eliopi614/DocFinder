"""Remove selected index entries, optionally recycling the underlying files."""

import ctypes
from ctypes import wintypes
import os
import sqlite3
import stat

FO_DELETE = 3
FOF_SILENT = 0x04
FOF_NOCONFIRMATION = 0x10
FOF_ALLOWUNDO = 0x40
FOF_WANTNUKEWARNING = 0x4000
DRIVE_FIXED = 3


class SHFILEOPSTRUCTW(ctypes.Structure):
    if ctypes.sizeof(ctypes.c_void_p) == 4:
        _pack_ = 1
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def recycle_file(path, owner=0):
    if os.name != "nt":
        raise OSError("当前系统不支持 Windows 回收站。")
    path = os.path.abspath(path)
    _, local_path = os.path.splitdrive(path)
    if any(character in local_path for character in ("*", "?", ":", "\0")):
        raise OSError("路径含 Windows 文件操作不支持的字符。")
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("只支持将普通文件移至回收站。")
    volume = ctypes.create_unicode_buffer(261)
    kernel = ctypes.windll.kernel32
    if not kernel.GetVolumePathNameW(os.path.realpath(path), volume, len(volume)):
        raise OSError("无法确认文件所在卷是否支持回收站。")
    if kernel.GetDriveTypeW(volume) != DRIVE_FIXED:
        raise OSError("该位置不支持安全移至本机回收站。")

    units = len(path.encode("utf-16-le", errors="surrogatepass")) // 2
    if units >= 260 or path.startswith("\\?\\"):
        raise OSError("此路径超出旧版 Windows 回收站接口支持的范围。")
    source = ctypes.create_unicode_buffer(path + "\0", units + 2)
    operation = SHFILEOPSTRUCTW(
        hwnd=owner, wFunc=FO_DELETE, pFrom=ctypes.addressof(source),
        fFlags=FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_WANTNUKEWARNING,
    )
    shell = ctypes.windll.shell32.SHFileOperationW
    shell.argtypes = (ctypes.POINTER(SHFILEOPSTRUCTW),)
    shell.restype = ctypes.c_int
    result = shell(ctypes.byref(operation))
    if result or operation.fAnyOperationsAborted:
        raise OSError(f"Windows 未完成回收站操作（返回码 0x{result:X}）。")
    try:
        os.lstat(path)
    except FileNotFoundError:
        return
    raise OSError("Windows 操作返回后，原路径仍有文件。")


def remove_selected(db, paths, *, recycle=False, owner=0):
    removed = []
    failed = []
    for path in paths:
        try:
            if recycle:
                recycle_file(path, owner)
        except OSError as exc:
            failed.append((path, str(exc)))
            continue
        try:
            db.delete_item(path)
        except sqlite3.Error as exc:
            note = "文件已移至回收站，但索引移除失败" if recycle else "索引移除失败"
            failed.append((path, f"{note}：{exc}"))
        else:
            removed.append(path)
    return removed, failed
