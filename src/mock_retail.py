"""Isolated in-memory retail tools for teaching and experiments."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from src.tool_execution import ToolDefinition, ToolOutcome, ToolRegistry

Identifier = Annotated[str, Field(pattern=r"^[A-Z]{2,4}-[0-9]{3}$")]
Quantity = Annotated[int, Field(ge=1, le=100)]
PriceCents = Annotated[int, Field(ge=0, le=1_000_000)]


class ToolArgs(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class OrderArgs(ToolArgs):
    order_id: Identifier


class ProductArgs(ToolArgs):
    product_id: Identifier


class TotalArgs(ToolArgs):
    unit_price_cents: PriceCents
    quantity: Quantity


class ReturnArgs(OrderArgs):
    quantity: Quantity


class MockRetail:
    def __init__(self):
        self.orders = {
            "ORD-101": {"status": "delivered", "quantity": 3, "returned": 0},
            "ORD-202": {"status": "pending", "quantity": 1, "returned": 0},
        }
        self.products = {"SKU-101": {"name": "Canvas bag", "unit_price_cents": 2599}}

    def get_order_details(self, order_id):
        order = self.orders.get(order_id)
        if order is None:
            return ToolOutcome({"order_id": order_id, "code": "order_not_found"}, ok=False)
        return {"order_id": order_id, **order}

    def get_product_details(self, product_id):
        product = self.products.get(product_id)
        if product is None:
            return ToolOutcome({"product_id": product_id, "code": "product_not_found"}, ok=False)
        return {"product_id": product_id, **product}

    def calculate_total(self, unit_price_cents, quantity):
        return {"unit_price_cents": unit_price_cents, "quantity": quantity,
                "total_cents": unit_price_cents * quantity}

    def return_items(self, order_id, quantity):
        order = self.orders.get(order_id)
        if (order is None or order["status"] != "delivered"
                or quantity > order["quantity"] - order["returned"]):
            return ToolOutcome({"code": "return_not_available"}, ok=False, effect_state="no_effect")
        order["returned"] += quantity
        return ToolOutcome({"order_id": order_id, "returned": order["returned"]}, effect_state="committed")

    def registry(self, *, include_mutating=True):
        registry = ToolRegistry()
        registry.register(ToolDefinition("get_order_details", "Look up an order by a supplied order ID.",
                                         OrderArgs, self.get_order_details))
        registry.register(ToolDefinition("get_product_details", "Look up a product by a supplied product ID.",
                                         ProductArgs, self.get_product_details))
        registry.register(ToolDefinition("calculate_total", "Multiply an integer unit price in cents by quantity.",
                                         TotalArgs, self.calculate_total))
        if include_mutating:
            registry.register(ToolDefinition("return_items", "Record a return in the in-memory demo.",
                                             ReturnArgs, self.return_items, is_mutating=True))
        return registry
