"""Reusable DocFinder controls, loaded only when requested."""

from importlib import import_module

_EXPORTS = {
    "dpi": ("init_dpi_awareness", "sync_scale"),
    "style": ("apply_v3_style",),
    "scroll": ("DfScrollFrame",),
    "table": ("DfTable", "TableRow"),
    "widgets": ("DfBadge", "DfButton", "DfCard", "DfChip", "DfHelpTip", "DfSearchBox",
                "DfSegmented", "DfStatusPill", "DfToggle"),
    "feedback": ("DfBanner", "DfEmptyState", "DfProgress", "DfToast"),
    "dialogs": ("DfConfirmSheet", "DfDialog"),
    "stepper": ("DfStepper",),
}
_MODULE_BY_EXPORT = {name: module for module, names in _EXPORTS.items() for name in names}
__all__ = tuple(_MODULE_BY_EXPORT)


def __getattr__(name):
    try:
        module = _MODULE_BY_EXPORT[name]
    except KeyError:
        raise AttributeError(name) from None
    value = getattr(import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value
