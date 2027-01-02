"""Read ordinal indices from numeric forms and pack attributes."""
from math import isfinite


def ordinal_index(value, reg):
    """Numeric ordinal tokens and declared lexical ordinals share one index."""
    try:
        index = float(value)
    except (TypeError, ValueError):
        index = reg.attrs.get(value, {}).get("ordinal_index")
    return int(index) if isinstance(index, (int, float)) and isfinite(index) and index > 0 and index == int(index) else None
