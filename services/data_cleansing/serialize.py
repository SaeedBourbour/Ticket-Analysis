"""JSON-safe serialization for pandas results in AJAX responses."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd


def dataframe_to_records(df: 'pd.DataFrame') -> list[dict[str, Any]]:
    import pandas as pd

    if df is None or df.empty:
        return []
    records = df.to_dict(orient='records')
    for row in records:
        for key, val in list(row.items()):
            if val is None:
                continue
            if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                row[key] = None
            elif pd.isna(val):
                row[key] = None
    return records
