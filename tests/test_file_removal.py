import ctypes
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import file_removal
from core.db import DocFinderDB
from core.models import ItemMeta


class FileRemovalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = DocFinderDB(self.folder / "test.db")
        self.addCleanup(self.db.close)

    def index(self, name):
        path = self.folder / name
        path.write_bytes(b"original data")
        self.db.upsert_item(path, ItemMeta(manual_tags=["test"], summary="sample"))
        return str(path)

    def test_index_only_never_calls_shell_and_preserves_original(self):
        path = self.index("keep.pdf")
        with patch.object(ctypes.windll.shell32, "SHFileOperationW") as shell:
            removed, failed = file_removal.remove_selected(self.db, [path])
        shell.assert_not_called()
        self.assertEqual((removed, failed), ([path], []))
        self.assertIsNone(self.db.get_item(path))
        self.assertEqual(Path(path).read_bytes(), b"original data")

    def test_recycle_flags_double_null_and_per_file_failure(self):
        good = self.index("可回收-😀.docx")
        blocked = self.index("正在使用.xlsx")
        cancelled = self.index("cancelled.pdf")
        parked = self.folder / "simulated recycle bin"
        parked.mkdir()
        seen = []

        def shell_call(pointer):
            operation = ctypes.cast(pointer, ctypes.POINTER(file_removal.SHFILEOPSTRUCTW)).contents
            path = ctypes.wstring_at(operation.pFrom)
            size = len(path.encode("utf-16-le")) // 2 + 2
            self.assertEqual(ctypes.wstring_at(operation.pFrom, size), path + "\0\0")
            self.assertEqual(operation.wFunc, 3)
            self.assertEqual(operation.fFlags & 0x54, 0x54)
            self.assertTrue(operation.fFlags & file_removal.FOF_WANTNUKEWARNING)
            seen.append(path)
            if path == good:
                Path(path).rename(parked / Path(path).name)
                return 0
            if path == cancelled:
                operation.fAnyOperationsAborted = True
                return 0
            return 32

        with patch.object(ctypes.windll.kernel32, "GetVolumePathNameW", return_value=1), \
             patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=3), \
             patch.object(ctypes.windll.shell32, "SHFileOperationW", side_effect=shell_call):
            removed, failed = file_removal.remove_selected(self.db, [good, blocked, cancelled], recycle=True)
        self.assertEqual(seen, [good, blocked, cancelled])
        self.assertEqual(removed, [good])
        self.assertEqual([path for path, _ in failed], [blocked, cancelled])
        self.assertIsNone(self.db.get_item(good))
        for path in (blocked, cancelled):
            self.assertEqual(self.db.get_item(path)["manual_tags"], ["test"])
            self.assertTrue(Path(path).exists())

    def test_unsupported_volume_and_missing_file_keep_index(self):
        path = self.index("network.pdf")
        missing = str(self.folder / "offline.pdf")
        self.db.upsert_item(missing, ItemMeta())
        with patch.object(ctypes.windll.kernel32, "GetVolumePathNameW", return_value=1), \
             patch.object(ctypes.windll.kernel32, "GetDriveTypeW", return_value=4), \
             patch.object(ctypes.windll.shell32, "SHFileOperationW") as shell:
            removed, failed = file_removal.remove_selected(self.db, [path, missing], recycle=True)
        shell.assert_not_called()
        self.assertFalse(removed)
        self.assertEqual([item[0] for item in failed], [path, missing])
        self.assertIsNotNone(self.db.get_item(path))
        self.assertIsNotNone(self.db.get_item(missing))
