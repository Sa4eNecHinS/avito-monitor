import json
from pathlib import Path

from mcp.server.mcpserver import MCPServer


server = MCPServer("fake-avito")
DETAILS = {
    "1": (None, "500 Вт"),
    "2": ("9 000 ₽", "499 Вт"),
    "3": ("10 001 ₽", "500 W"),
    "4": ("11 000 ₽", "400 W"),
    "5": (None, "не указана"),
}


def listing(item_id: str, title: str | None = None) -> dict:
    return {
        "id": item_id,
        "title": title or f"Объявление {item_id}",
        "url": f"https://example.test/{item_id}",
        "price": None if item_id == "5" else "10 000 ₽",
        "date": "2026-01-01",
        "is_reserved": item_id == "5",
        "has_delivery": False,
    }


@server.tool()
def avito_search(
    query: str, location: str, price_min: int | None, price_max: int | None,
    sort: str, limit: int,
) -> dict[str, str]:
    if query == "первый":
        items = [listing(item_id) for item_id in ("1", "2", "3", "4")]
    else:
        items = [listing("1", "Дубликат"), listing("5"), listing("6"), listing("7")]
    return {"result": json.dumps({"items": items}, ensure_ascii=False)}


@server.tool()
def avito_get_item_details(url: str) -> dict[str, str]:
    item_id = url.rsplit("/", 1)[-1]
    with Path("enrichment.log").open("a", encoding="utf-8") as log:
        print(item_id, file=log)
    if item_id not in DETAILS:
        return {"result": json.dumps({"error": "fake detail failure"})}
    price, power = DETAILS[item_id]
    details = {
        "price": price,
        "params": [f"Мощность: {power}"],
        "description": f"Описание {item_id}",
        "address": "Город",
        "images": [],
        "seller": {},
    }
    return {"result": json.dumps(details, ensure_ascii=False)}


if __name__ == "__main__":
    server.run()
