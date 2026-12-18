"""
Ctx — the only surface a function script touches for reporting.

A function calls ctx.log(step, **detail) for intermediary steps.
It never sees the receipt path, the config, or the receipt module
directly — that keeps the "one way in, one way out" contract
enforceable by inspection: if a function imports cz_core.receipt or
cz_core.config itself, that's a visible contract violation.
"""

from . import receipt as _receipt


class Ctx:
    def __init__(self, receipt_file_path, fn_tag: str):
        self._path = receipt_file_path
        self._tag = fn_tag

    def log(self, step: str, **detail) -> None:
        _receipt.intermediary(self._path, self._tag, step, **detail)  # positional — see receipt.py note
