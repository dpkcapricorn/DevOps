"""Spreadsheet exports are generated in memory; no private files in the checkout."""

import io

import pandas as pd


def spreadsheets(rows):
    frame = pd.DataFrame(rows)
    # External security names and free-text notes must not become formulas.
    safe = frame.map(lambda x: "'" + x if isinstance(x, str) and
                     x.lstrip().startswith(("=", "+", "-", "@")) else x)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter",
                        engine_kwargs={"options": {"strings_to_formulas": False,
                                                   "strings_to_urls": False}}) as writer:
        frame.to_excel(writer, index=False, sheet_name="Portfolio", freeze_panes=(1, 1))
        sheet = writer.sheets["Portfolio"]
        sheet.autofit(340)
        sheet.autofilter(0, 0, len(frame), len(frame.columns) - 1)
    return safe.to_csv(index=False).encode("utf-8-sig"), output.getvalue()
