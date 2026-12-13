from typing import TypedDict


class Item(TypedDict):
    sku: str
    quantity: int


class Inventory(TypedDict):
    warehouse: str
    low_stock_threshold: int
    items: list[Item]


class Summary(TypedDict):
    warehouse: str
    sku_count: int
    total_units: int
    low_stock_skus: list[str]


DEMO_INVENTORY: Inventory = {
    "warehouse": "Harbor Depot",
    "low_stock_threshold": 5,
    "items": [
        {"sku": "LANTERN", "quantity": 3},
        {"sku": "ROPE", "quantity": 12},
        {"sku": "GLOVES", "quantity": 0},
    ],
}


def parse_inventory(data: object) -> Inventory:
    if not isinstance(data, dict):
        raise ValueError("inventory must be a JSON object")

    warehouse = data.get("warehouse")
    threshold = data.get("low_stock_threshold")
    raw_items = data.get("items")
    if not isinstance(warehouse, str) or not warehouse.strip():
        raise ValueError("warehouse must be a non-empty string")
    if type(threshold) is not int or threshold < 0:
        raise ValueError("low_stock_threshold must be a non-negative integer")
    if not isinstance(raw_items, list):
        raise ValueError("items must be an array")

    items: list[Item] = []
    seen: set[str] = set()
    for index, raw_item in enumerate(raw_items, start=1):
        if not isinstance(raw_item, dict):
            raise ValueError(f"item {index} must be an object")
        sku = raw_item.get("sku")
        quantity = raw_item.get("quantity")
        if not isinstance(sku, str) or not sku.strip():
            raise ValueError(f"item {index} must have a non-empty sku")
        sku = sku.strip()
        if sku in seen:
            raise ValueError(f"duplicate sku {sku}")
        if type(quantity) is not int or quantity < 0:
            raise ValueError(f"quantity for {sku} must be a non-negative integer")
        seen.add(sku)
        items.append({"sku": sku, "quantity": quantity})

    return {
        "warehouse": warehouse.strip(),
        "low_stock_threshold": threshold,
        "items": items,
    }


def summarize(inventory: Inventory) -> Summary:
    items = inventory["items"]
    threshold = inventory["low_stock_threshold"]
    return {
        "warehouse": inventory["warehouse"],
        "sku_count": len(items),
        "total_units": sum(item["quantity"] for item in items),
        "low_stock_skus": sorted(
            item["sku"] for item in items if item["quantity"] <= threshold
        ),
    }
