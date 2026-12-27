"""Reading tables from outside, and what counts as a number or a date.

Nothing in a file is ever run or treated as an instruction. It is only data.
"""

import csv
import io
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MAX_CHARACTERS = 2_000_000
MAX_ROWS = 20_000
MAX_COLUMNS = 50
MAX_NAME = 100
MAX_GROUPS = 10  # More than this is too many to compare.

# Numbers may use commas for thousands. They are read to 4 decimals, and columns
# with values beyond a billion (often phone or ID numbers) are treated as text.
NUMBER = re.compile(r"[+-]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?", re.ASCII)
LARGEST_NUMBER = 10**9
SMALLEST_STEP = Decimal("0.0001")
DATE = re.compile(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", re.ASCII)


# Cells that a spreadsheet program may run instead of showing. "-5" and "+91 98765" are fine.
FORMULA = re.compile(r"=|[+@-].*[(|!]", re.DOTALL)


class BadFile(ValueError):
    """The file cannot be used. The message explains why, for a person to read."""


@dataclass
class Table:
    name: str
    kinds: dict[str, str]  # Column name: "number", "date" or "text"
    rows: list[dict[str, str]]

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kinds": self.kinds, "rows": self.rows}


def to_number(cell: str) -> Decimal | None:
    if not NUMBER.fullmatch(cell):
        return None
    number = Decimal(cell.replace(",", ""))
    if abs(number) > LARGEST_NUMBER:
        return None
    return number.quantize(SMALLEST_STEP, ROUND_HALF_UP)


def read_table(name: str, content: str) -> Table:
    """Read a CSV file, or raise BadFile with a clear reason."""
    if len(content) > MAX_CHARACTERS:
        raise BadFile(f"{name} is too large. The limit is {MAX_CHARACTERS:,} characters.")
    if "\0" in content:
        raise BadFile(f"{name} is not a text file.")
    reader = csv.reader(io.StringIO(content.removeprefix("\ufeff"), newline=""), strict=True)
    try:
        header = [cell.strip() for cell in next(reader, [])]
        _check_header(name, header)
        rows = []
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # Blank lines are common at the end of a file.
            if len(cells) != len(header):
                raise BadFile(
                    f"{name}, line {reader.line_num}: expected {len(header)} columns "
                    f"but found {len(cells)}."
                )
            if len(rows) == MAX_ROWS:
                raise BadFile(f"{name} has too many rows. The limit is {MAX_ROWS:,}.")
            rows.append({c: cell.strip() for c, cell in zip(header, cells, strict=True)})
    except csv.Error as error:
        raise BadFile(f"{name}, line {reader.line_num}: {error}.") from error
    if not rows:
        raise BadFile(f"{name} has no rows under its header.")
    return Table(name, {column: _kind(rows, column) for column in header}, rows)


def refuse_formulas(table: Table) -> None:
    """For tables that agents make. A person's own files are theirs to decide about."""
    for row in [dict.fromkeys(table.kinds), *table.rows]:
        for cell in [*row.keys(), *row.values()]:
            if cell and FORMULA.match(cell):
                raise BadFile(f"{table.name} has a cell that a spreadsheet program could run.")


def groups_in(kinds: dict[str, str], rows: list[dict[str, str]]) -> dict[str, list[str]]:
    """Columns that sort rows into a few groups, such as shops, with the groups' names."""
    groups = {}
    for column in kinds:
        names = {row[column] for row in rows if row[column]}
        if 2 <= len(names) <= MAX_GROUPS and all(len(name) <= 200 for name in names):
            groups[column] = sorted(names)
    return groups


def _check_header(name: str, header: list[str]) -> None:
    if not header:
        raise BadFile(f"{name} is empty.")
    if len(header) > MAX_COLUMNS:
        raise BadFile(f"{name} has too many columns. The limit is {MAX_COLUMNS}.")
    if not all(header):
        raise BadFile(f"{name} has a column without a name.")
    if any(len(column) > MAX_NAME for column in header):
        raise BadFile(f"{name} has a column name longer than {MAX_NAME} characters.")
    if len(set(header)) != len(header):
        raise BadFile(f"{name} has two columns with the same name.")


def _kind(rows: list[dict[str, str]], column: str) -> str:
    cells = [row[column] for row in rows if row[column]]
    if cells and all(to_number(cell) is not None for cell in cells):
        return "number"
    if cells and all(DATE.fullmatch(cell) for cell in cells):
        return "date"
    return "text"
