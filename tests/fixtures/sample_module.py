"""Sample module for testing the parser."""

import os
import sys
from typing import Optional


def calculate_shipping(weight: float, distance: float) -> float:
    """Calculate shipping cost based on weight and distance."""
    base_rate = 2.5
    return base_rate * weight * (distance / 100)


def create_order(item_id: str, quantity: int) -> dict:
    """Create a new order."""
    shipping = calculate_shipping(weight=1.0, distance=500)
    return {"item_id": item_id, "quantity": quantity, "shipping": shipping}


class OrderProcessor:
    """Handles order processing logic."""

    def __init__(self, tax_rate: float = 0.1):
        self.tax_rate = tax_rate

    def process(self, order: dict) -> dict:
        """Process an order and apply tax."""
        total = order.get("shipping", 0) * (1 + self.tax_rate)
        return {**order, "total": total}

    def validate(self, order: dict) -> bool:
        """Validate order fields."""
        return bool(order.get("item_id") and order.get("quantity", 0) > 0)
