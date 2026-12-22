"""Build data/unit_stats_variants/current.json: a second set of unit stats for the web app.

Compares two copies of the NTW3 database pack, the stock one and a rebalanced one, and
records the accuracy and reload skill of every app card whose values differ. The packs are
only read, and never belong in the repo.

The app carries no other second value, so the tool refuses when the packs differ in any
other way it could show: another column of the unit stats table, a projectile's effective
range, or the units, battle entities, permissions, command ratings or gun tables. Columns
are named by the headers of source/tables/*.tsv. build_web_data.py picks the file up.

Run:  python tools/build_unit_stats_variant.py --stock STOCK.pack --new NEW.pack --id ID --label LABEL
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TABLES_DIR = PROJECT_ROOT / "source" / "tables"
UNITS_CSV = PROJECT_ROOT / "data" / "generated" / "ntw3_army_builder_units.csv"
OUTPUT_JSON = PROJECT_ROOT / "data" / "unit_stats_variants" / "current.json"

STATS_ENTRY = "db\\unit_stats_land_tables\\ntw3_unit_stats_land"
PROJECTILES_ENTRY = "db\\projectiles_tables\\ntw3_land_projectiles"
# Column types in the order of the TSV header: s = u16 length + UTF-16LE, o = presence
# byte + s, i = int32, h = int16, f = float32, b = one-byte bool.
STATS_SCHEMA = "siiisoossssisiooossoooobooiissoiosiiiissssiifffffffibbbbbbbbbbbbbbfffbbbbbbbbbbbbbbbbooob"
STATS_VERSION = 5
PROJECTILES_SCHEMA = "ssssooosiosiiiffffooohfiiofissoooo"
PROJECTILES_VERSION = 1

# (unit stats column, CSV column), in the order of the values in the output.
VARIANT_COLUMNS = (("core_marksmanship", "accuracy"), ("core_loading_skill", "reload_skill"))
# Projectile columns the app displays nowhere, so they may differ.
UNSHOWN_PROJECTILE_COLUMNS = {"marksmanship_bonus", "base_reload_time", "base_misfire_chance"}
# Tables behind the rest of a card: any difference at all is refused.
FROZEN_TABLES = (
    "units_tables", "battle_entities_tables", "units_to_exclusive_faction_permissions_tables",
    "mp_general_command_ratings_tables", "gun_type_to_projectiles_tables", "unit_stats_land_tables",
    "projectiles_tables",
)
# The same suffix as COMMANDER_SUFFIX_RE in build_ntw3_army_builder_database.py.
COMMANDER_SUFFIX_RE = re.compile(r"_com_\d+$")


class VariantError(Exception):
    pass


def read_pack(path: Path) -> tuple[str, dict[str, bytes]]:
    """(sha256, {entry name: bytes}) of an uncompressed PFH0 pack."""
    data = path.read_bytes()
    if data[:4] != b"PFH0":
        raise VariantError(f"{path} is not a PFH0 pack")
    _, _, pack_index_size, count, file_index_size = struct.unpack_from("<5I", data, 4)
    at = 24 + pack_index_size
    body = at + file_index_size
    entries: dict[str, bytes] = {}
    for _ in range(count):
        size = struct.unpack_from("<I", data, at)[0]
        end = data.index(b"\0", at + 4)
        entries[data[at + 4:end].decode("latin-1")] = data[body:body + size]
        at, body = end + 1, body + size
    if body != len(data):
        raise VariantError(f"{path}: entry sizes do not add up to the file size")
    return hashlib.sha256(data).hexdigest(), entries


def decode_table(data: bytes, schema: str, version: int, name: str) -> list[tuple]:
    """Every row of a versioned db table; the rows must use up the entry exactly."""
    if data[:4] != b"\xfc\xfd\xfe\xff" or struct.unpack_from("<I", data, 4)[0] != version:
        raise VariantError(f"{name}: expected table version {version}")
    count = struct.unpack_from("<I", data, 9)[0]
    at = 13

    def take(size: int) -> bytes:
        nonlocal at
        chunk = data[at:at + size]
        if len(chunk) != size:
            raise VariantError(f"{name}: table ends inside a row")
        at += size
        return chunk

    def flag() -> bool:
        value = take(1)[0]
        if value > 1:
            raise VariantError(f"{name}: not a boolean byte at offset {at - 1}")
        return bool(value)

    def text() -> str:
        return take(2 * struct.unpack("<H", take(2))[0]).decode("utf-16le")

    readers = {
        "s": text,
        "o": lambda: text() if flag() else "",
        "b": flag,
        "h": lambda: struct.unpack("<h", take(2))[0],
        "i": lambda: struct.unpack("<i", take(4))[0],
        "f": lambda: struct.unpack("<f", take(4))[0],
    }
    columns = [readers[kind] for kind in schema]
    rows = [tuple(read() for read in columns) for _ in range(count)]
    if at != len(data):
        raise VariantError(f"{name}: {len(data) - at} bytes left after the last row")
    return rows


def tsv_header(path: Path) -> list[str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return next(csv.reader(handle, delimiter="\t"))


def changed_columns(stock: list[tuple], new: list[tuple], header: list[str], name: str) -> dict[str, int]:
    """{column: rows that differ}, comparing two tables of the same keys row by row."""
    if [row[0] for row in stock] != [row[0] for row in new]:
        raise VariantError(f"{name}: the two packs do not list the same rows in the same order")
    changed: dict[str, int] = {}
    for a, b in zip(stock, new):
        if a != b:
            for column, x, y in zip(header, a, b):
                if x != y:
                    changed[column] = changed.get(column, 0) + 1
    return changed


def decode_pair(stock: dict, new: dict, entry: str, schema: str, version: int, header: list[str]):
    """(stock rows, new rows, changed columns) of one table."""
    name = entry.rsplit("\\", 1)[-1]
    if len(header) != len(schema):
        raise VariantError(f"{name}: the TSV header has {len(header)} columns, the schema {len(schema)}")
    if entry not in stock or entry not in new:
        raise VariantError(f"{name}: missing from a pack")
    a = decode_table(stock[entry], schema, version, name)
    b = decode_table(new[entry], schema, version, name)
    return a, b, changed_columns(a, b, header, name)


def check_other_tables(stock: dict[str, bytes], new: dict[str, bytes]) -> list[str]:
    """Refuse a change to a table behind the cards; return the other db tables that differ."""
    compared = {STATS_ENTRY, PROJECTILES_ENTRY}
    differing = sorted(
        entry for entry in set(stock) | set(new)
        if entry.startswith("db\\") and entry not in compared and stock.get(entry) != new.get(entry)
    )
    frozen = [entry for entry in differing if entry.split("\\")[1] in FROZEN_TABLES]
    if frozen:
        raise VariantError("the app's data would be stale, these tables differ: " + ", ".join(frozen))
    return differing


def resolve_rows(rows: list[tuple]) -> dict[str, int]:
    """{unit key: row index} for the keys with one row, or only identical copies of one."""
    first: dict[str, int] = {}
    conflicting: set[str] = set()
    for index, row in enumerate(rows):
        if rows[first.setdefault(row[0], index)] != row:
            conflicting.add(row[0])
    return {key: index for key, index in first.items() if key not in conflicting}


def resolve_stats_row(unit_key: str, unique: dict[str, int], first: dict[str, int]) -> int | None:
    """resolve_stats() of build_ntw3_army_builder_database.py, on row indices: the unit's
    unambiguous row, else its base unit's, else the first declared row of either."""
    keys = [unit_key]
    if COMMANDER_SUFFIX_RE.search(unit_key):
        keys.append(COMMANDER_SUFFIX_RE.sub("", unit_key))
    for lookup in (unique, first):
        for key in keys:
            if key in lookup:
                return lookup[key]
    return None


def variant_units(stock: list[tuple], new: list[tuple], header: list[str],
                  cards: list[dict[str, str]]) -> dict[str, list[int]]:
    """{unit key: [accuracy, reload skill]} of the app cards whose values differ.

    Every card's stock values must first equal the ones the app already shows, which
    proves the pack is the version the app was built from and the rows resolve alike."""
    columns = [header.index(column) for column, _ in VARIANT_COLUMNS]
    unique = resolve_rows(stock)
    first: dict[str, int] = {}
    for index, row in enumerate(stock):
        first.setdefault(row[0], index)
    units: dict[str, list[int]] = {}
    mismatches: list[str] = []
    for card in cards:
        unit_key = card["unit_key"]
        index = resolve_stats_row(unit_key, unique, first)
        before = [None, None] if index is None else [stock[index][c] for c in columns]
        shown = [card[column] for _, column in VARIANT_COLUMNS]
        if ["" if v is None else str(v) for v in before] != shown:
            mismatches.append(f"{card['faction_key']}/{unit_key}: app {shown}, pack {before}")
        elif index is not None:
            after = [new[index][c] for c in columns]
            if after != before:
                units[unit_key] = after
    if mismatches:
        raise VariantError(f"{len(mismatches)} cards disagree with the stock pack:\n  "
                           + "\n  ".join(mismatches[:20]))
    return dict(sorted(units.items()))


def render(meta: dict[str, str], units: dict[str, list[int]]) -> str:
    """The JSON file, one unit per line so that diffs read well."""
    head = "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in meta.items())
    body = ",\n".join(f"    {json.dumps(k)}: {json.dumps(v, separators=(',', ':'))}" for k, v in units.items())
    return "{\n" + head + '  "units": {\n' + body + "\n  }\n}\n"


def build(args: argparse.Namespace) -> None:
    stock_sha, stock = read_pack(args.stock)
    new_sha, new = read_pack(args.new)

    for entry in check_other_tables(stock, new):
        print(f"note: {entry} differs; the app does not read it")

    header = tsv_header(TABLES_DIR / "ntw3_land_projectiles.tsv")
    _, _, changed = decode_pair(stock, new, PROJECTILES_ENTRY, PROJECTILES_SCHEMA, PROJECTILES_VERSION, header)
    shown = sorted(set(changed) - UNSHOWN_PROJECTILE_COLUMNS)
    if shown:
        raise VariantError("projectile columns differ (effective ranges must not): " + ", ".join(shown))
    print("projectiles: effective ranges unchanged"
          + (f"; ignoring differences the app does not show: {', '.join(sorted(changed))}" if changed else ""))

    header = tsv_header(TABLES_DIR / "ntw3_unit_stats_land.tsv")
    a, b, changed = decode_pair(stock, new, STATS_ENTRY, STATS_SCHEMA, STATS_VERSION, header)
    other = sorted(set(changed) - {column for column, _ in VARIANT_COLUMNS})
    if other:
        raise VariantError("unit stats columns other than accuracy and reload differ: " + ", ".join(other))

    with UNITS_CSV.open(newline="", encoding="utf-8-sig") as handle:
        cards = list(csv.DictReader(handle))
    units = variant_units(a, b, header, cards)
    if not units:
        raise VariantError("no app card differs between the two packs")

    meta = {"id": args.id, "label": args.label, "baseSha256": stock_sha, "packSha256": new_sha}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(render(meta, units).replace("\n", "\r\n").encode("utf-8"))
    print(f"cards={len(cards)}")
    print(f"cards_changed={sum(1 for c in cards if c['unit_key'] in units)}")
    print(f"units_changed={len(units)}")
    print(f"Wrote: {args.out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stock", type=Path, required=True, help="the database pack the app was built from")
    parser.add_argument("--new", type=Path, required=True, help="the rebalanced database pack")
    parser.add_argument("--id", required=True)
    parser.add_argument("--label", required=True, help="shown in the app's settings")
    parser.add_argument("--out", type=Path, default=OUTPUT_JSON)
    try:
        build(parser.parse_args(argv))
    except (VariantError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
