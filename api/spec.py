import json
from functools import lru_cache

from game.engine import ROOT, DEFS


def references(value):
    if isinstance(value, dict):
        if "$ref" in value and "#/$defs/" in value["$ref"]:
            return {
                "$ref": "#/components/schemas/" + value["$ref"].split("#/$defs/")[1]
            }
        return {key: references(item) for key, item in value.items()}
    if isinstance(value, list):
        return [references(item) for item in value]
    return value


@lru_cache(maxsize=1)
def openapi():
    contract = json.loads((ROOT / "api/openapi.json").read_text())
    contract["components"]["schemas"] = DEFS
    return references(contract)
