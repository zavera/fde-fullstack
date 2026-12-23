"""List price from products.csv; contract customers get a stubbed, configurable discount."""

from decimal import ROUND_HALF_UP, Decimal

from pipeline.config import CONFIG
from pipeline.matching import catalog


def discount_for(tier):
    return Decimal(str(CONFIG["discount_by_tier"].get(tier, 0)))


def price(part, quantity, unit, tier, unit_unclear=False):
    """None when there is no part. Never estimates: the only price source is the catalog."""
    if not part:
        return None
    product = catalog()[0][part]
    unit_price = Decimal(product["list_price"])
    discount = discount_for(tier)
    unit_price = (unit_price * (1 - discount)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    mismatch = bool(unit) and unit != product["unit"] or unit_unclear and not unit
    total = None if mismatch else unit_price * Decimal(str(quantity or 1))
    return {"list_price": float(product["list_price"]), "discount": float(discount),
            "unit_price": float(unit_price), "price_unit": product["unit"],
            "quantity_priced": None if mismatch else (quantity or 1),
            "total": None if total is None else float(total.quantize(Decimal("0.01"), ROUND_HALF_UP))}
