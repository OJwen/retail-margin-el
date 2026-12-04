"""The 15-SKU catalogue shared by the inventory and orders sources.

Prices are set the way a real retailer sets them: retail price is roughly 2x
the landed cost (unit cost + freight + duty), which yields a ~50% gross margin
before marketplace commission. Three SKUs are deliberately on clearance and
priced just above landed cost, so the "margin below 15%" flag has real cases to
catch instead of never firing.
"""

from __future__ import annotations

PRODUCTS = [
    # sku, name, category, supplier_unit_cost_cny, retail_price_aud, reorder_point
    ("HMW-001", "Ceramic Pour-Over Set", "homewares", 68.00, 39.99, 60),
    ("HMW-002", "Linen Table Runner", "homewares", 22.50, 14.99, 90),
    ("HMW-003", "Stoneware Dinner Plate x4", "homewares", 96.00, 54.99, 50),
    ("HMW-004", "Bamboo Storage Basket", "homewares", 31.00, 17.99, 80),
    ("HMW-005", "Glass Storage Jar 1L", "homewares", 14.00, 4.49, 120),   # clearance
    ("APP-001", "Merino Blend Crew Knit", "apparel", 145.00, 89.99, 45),
    ("APP-002", "Cotton Oversized Tee", "apparel", 38.00, 24.99, 110),
    ("APP-003", "Linen Wide-Leg Trouser", "apparel", 112.00, 69.99, 50),
    ("APP-004", "Ribbed Beanie", "apparel", 16.00, 9.99, 140),
    ("APP-005", "Puffer Vest", "apparel", 210.00, 64.99, 40),             # clearance
    ("ELE-001", "USB-C 65W Charger", "electronics", 88.00, 47.99, 70),
    ("ELE-002", "Bluetooth Speaker Mini", "electronics", 132.00, 69.99, 55),
    ("ELE-003", "Wireless Charging Pad", "electronics", 54.00, 29.99, 85),
    ("ELE-004", "Braided USB-C Cable 2m", "electronics", 18.00, 9.99, 160),
    ("ELE-005", "Noise-Cancelling Earbuds", "electronics", 245.00, 71.99, 40),  # clearance
]

COLUMNS = [
    "sku",
    "product_name",
    "category",
    "supplier_unit_cost_cny",
    "retail_price_aud",
    "reorder_point",
]


def as_records() -> list[dict]:
    return [dict(zip(COLUMNS, row)) for row in PRODUCTS]
