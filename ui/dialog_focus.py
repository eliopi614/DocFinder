"""Keep owned dialogs visible after native message boxes close."""


def refocus(window):
    if window is None or not window.winfo_exists():
        return False
    window.deiconify()
    window.lift()
    window.focus_force()
    return True


def owned_message(window, show, *args):
    try:
        return show(*args, parent=window)
    finally:
        refocus(window)
