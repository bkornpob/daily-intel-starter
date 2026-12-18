"""
cz_core — the C-ZONE orchestration engine.

This package owns everything that is NOT function business-logic:
config resolution, receipt writing, function discovery, and CLI dispatch.

Contract with function scripts (see functions/*/run.py):
  IN:  a function receives only `args` (parsed by cz_core) and `ctx`
       (a handle for reporting intermediary steps). It never reads
       czone.config.json or a receipt file directly.
  OUT: a function returns a plain dict. cz_core turns that into the
       END receipt record. It never writes a receipt file itself.
"""

__version__ = "0.1.0"
