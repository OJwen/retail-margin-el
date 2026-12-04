"""Source registry.

Adding a source means: write the module, import it here, register it. Nothing
in ingest_retail.py changes.

DATA_SOURCE_MODE (synthetic | csv) is read by each adapter, so the same
pipeline can run on generated proof data or a real client export.
"""

from __future__ import annotations

from . import base, catalog, fx_rates, inventory, orders

base.register(fx_rates.SPEC, fx_rates.fetch)
base.register(inventory.SPEC, inventory.fetch)
base.register(orders.SPEC, orders.fetch)

__all__ = ["base", "catalog", "fx_rates", "inventory", "orders"]
