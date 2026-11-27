"""Windows DPI setup, Tk scaling, and centered window geometry."""
import ctypes
from ctypes import wintypes
import sys

from ui import theme

_dpi_initialized = False


def init_dpi_awareness():
    global _dpi_initialized
    if sys.platform != "win32" or _dpi_initialized:
        return
    user32 = ctypes.windll.user32
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            _dpi_initialized = True
            return
    except AttributeError:
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            _dpi_initialized = True
            return
    except (AttributeError, OSError):
        pass
    user32.SetProcessDPIAware()
    _dpi_initialized = True


def sync_scale(root):
    dpi = root.winfo_fpixels("1i")
    theme.set_scale(dpi / 96.0)
    root.tk.call("tk", "scaling", dpi / 72.0)
    return theme.get_scale()


def _monitor_work_rect(window):
    """Return ``(left, top, width, height)`` of the monitor usable work area."""
    if sys.platform == "win32":
        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("bounds", wintypes.RECT),
                        ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        find_monitor = user32.MonitorFromWindow
        find_monitor.argtypes = (wintypes.HWND, wintypes.DWORD)
        find_monitor.restype = wintypes.HMONITOR
        read_monitor = user32.GetMonitorInfoW
        read_monitor.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MonitorInfo))
        read_monitor.restype = wintypes.BOOL
        try:
            monitor = find_monitor(window.winfo_id(), 2)
            info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
            if monitor and read_monitor(monitor, ctypes.byref(info)):
                return (
                    int(info.work.left),
                    int(info.work.top),
                    max(1, int(info.work.right - info.work.left)),
                    max(1, int(info.work.bottom - info.work.top)),
                )
        except Exception:
            pass
    return 0, 0, max(1, window.winfo_screenwidth()), max(1, window.winfo_screenheight())


def _monitor_work_area(window):
    _left, _top, width, height = _monitor_work_rect(window)
    return width, height


def center_window(window, parent=None, *, width=None, height=None):
    """Center ``window`` on ``parent`` (if visible) or on the monitor work area."""
    try:
        window.update_idletasks()
        w = int(width) if width is not None else max(window.winfo_width(), window.winfo_reqwidth())
        h = int(height) if height is not None else max(window.winfo_height(), window.winfo_reqheight())
        if w <= 1 or h <= 1:
            return
        ref = parent if parent is not None else window
        left, top, work_w, work_h = _monitor_work_rect(ref)

        x = left + (work_w - w) // 2
        y = top + (work_h - h) // 2
        if parent is not None:
            try:
                owner = parent.winfo_toplevel()
                owner.update_idletasks()
                if owner.winfo_ismapped() and owner.winfo_width() > 1 and owner.winfo_height() > 1:
                    x = owner.winfo_rootx() + (owner.winfo_width() - w) // 2
                    y = owner.winfo_rooty() + (owner.winfo_height() - h) // 2
            except Exception:
                pass

        max_x = left + max(0, work_w - w)
        max_y = top + max(0, work_h - h)
        x = max(left, min(x, max_x))
        y = max(top, min(y, max_y))
        window.geometry(f"{w}x{h}+{x}+{y}")
    except Exception:
        pass


def set_window_size(window, width, height, *, minimum=None, center_on=None, center=True):
    """Fit scaled client dimensions to the monitor's usable work area and center."""
    available_width, available_height = _monitor_work_area(center_on or window)
    available_width = max(1, available_width - theme.S(16))
    available_height = max(1, available_height - theme.S(40))
    size = (min(theme.S(width), available_width), min(theme.S(height), available_height))
    if minimum is not None:
        window.minsize(*(min(theme.S(value), actual) for value, actual in zip(minimum, size)))
    if center:
        center_window(window, parent=center_on, width=size[0], height=size[1])
    else:
        window.geometry(f"{size[0]}x{size[1]}")
