from __future__ import annotations

from io import BytesIO
from typing import Iterable, List

import pandas as pd

from .utils import EXPECTED_COLUMNS


def rows_to_excel(rows: Iterable[dict]) -> bytes:
    normalized_rows: List[dict] = []
    for row in rows:
        normalized_rows.append({column: row.get(column, "") for column in EXPECTED_COLUMNS})
    dataframe = pd.DataFrame(normalized_rows, columns=EXPECTED_COLUMNS)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dataframe.to_excel(writer, index=False, sheet_name="voters")
    output.seek(0)
    return output.getvalue()
