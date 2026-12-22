"""Tests for tools/build_unit_stats_variant.py on small synthetic packs and tables."""

from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from tools import build_unit_stats_variant as variant

HEADER = ["key", "men", "core_marksmanship", "core_loading_skill"]
SCHEMA = "siii"


def text(value: str) -> bytes:
    return struct.pack("<H", len(value)) + value.encode("utf-16le")


def table(rows: list[tuple], version: int = 5) -> bytes:
    body = b"".join(text(key) + struct.pack("<3i", *numbers) for key, *numbers in rows)
    return b"\xfc\xfd\xfe\xff" + struct.pack("<IBI", version, 1, len(rows)) + body


def card(unit_key: str, accuracy: str, reload_skill: str) -> dict[str, str]:
    return {"unit_key": unit_key, "faction_key": "f", "accuracy": accuracy, "reload_skill": reload_skill}


class PackAndTableTests(unittest.TestCase):
    def test_reads_a_pack(self) -> None:
        entries = {"db\\a\\x": b"one", "db\\b\\y": b"three"}
        index = b"".join(struct.pack("<I", len(v)) + k.encode() + b"\0" for k, v in entries.items())
        data = b"PFH0" + struct.pack("<5I", 3, 0, 0, len(entries), len(index)) + index + b"".join(entries.values())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "p.pack"
            path.write_bytes(data)
            self.assertEqual(variant.read_pack(path)[1], entries)
            path.write_bytes(data + b"x")
            with self.assertRaises(variant.VariantError):
                variant.read_pack(path)

    def test_decodes_rows_and_rejects_bad_tables(self) -> None:
        data = table([("u1", 100, 30, 40)])
        self.assertEqual(variant.decode_table(data, SCHEMA, 5, "t"), [("u1", 100, 30, 40)])
        for bad in (data + b"\0", data[:-1], table([], version=6)):
            with self.assertRaises(variant.VariantError):
                variant.decode_table(bad, SCHEMA, 5, "t")

    def test_changed_columns_are_named(self) -> None:
        stock = [("u1", 100, 30, 40), ("u2", 50, 30, 40)]
        new = [("u1", 100, 29, 40), ("u2", 60, 28, 40)]
        self.assertEqual(variant.changed_columns(stock, new, HEADER, "t"), {"core_marksmanship": 2, "men": 1})
        with self.assertRaises(variant.VariantError):
            variant.changed_columns(stock, stock[::-1], HEADER, "t")

    def test_header_must_match_the_schema(self) -> None:
        packs = {"db\\t\\x": table([])}
        with self.assertRaises(variant.VariantError):
            variant.decode_pair(packs, packs, "db\\t\\x", SCHEMA, 5, HEADER[:-1])

    def test_a_change_to_another_card_table_is_refused(self) -> None:
        stock = {"db\\units_tables\\u": b"1", "db\\uniforms_tables\\u": b"1"}
        self.assertEqual(variant.check_other_tables(stock, dict(stock, **{"db\\uniforms_tables\\u": b"2"})),
                         ["db\\uniforms_tables\\u"])
        for new in (dict(stock, **{"db\\units_tables\\u": b"2"}),
                    dict(stock, **{"db\\units_tables\\added": b"1"})):
            with self.assertRaises(variant.VariantError):
                variant.check_other_tables(stock, new)


class VariantUnitsTests(unittest.TestCase):
    STOCK = [
        ("u_plain", 100, 30, 40),
        ("u_same", 100, 20, 20),
        ("u_dup", 100, 31, 41),            # first declared row
        ("u_dup", 100, 35, 45),            # inert balance edit
        ("u_base", 100, 33, 43),
        ("u_base_com_1", 100, 50, 60),     # ambiguous own rows: the base unit's row wins
        ("u_base_com_1", 100, 51, 61),
    ]

    def new(self) -> list[tuple]:
        return [(k, men, a if k == "u_same" else a - 1, r if k == "u_same" else r - 2)
                for k, men, a, r in self.STOCK]

    def test_only_changed_cards_with_resolved_duplicates(self) -> None:
        cards = [card("u_plain", "30", "40"), card("u_plain", "30", "40"), card("u_same", "20", "20"),
                 card("u_dup", "31", "41"), card("u_base_com_1", "33", "43"),
                 card("u_base_com_2", "33", "43"), card("u_unknown", "", "")]
        units = variant.variant_units(self.STOCK, self.new(), HEADER, cards)
        self.assertEqual(list(units), ["u_base_com_1", "u_base_com_2", "u_dup", "u_plain"])
        self.assertEqual(units["u_dup"], [30, 39])
        self.assertEqual(units["u_base_com_1"], [32, 41])

    def test_a_card_that_disagrees_with_the_stock_pack_fails(self) -> None:
        with self.assertRaisesRegex(variant.VariantError, "f/u_dup"):
            variant.variant_units(self.STOCK, self.new(), HEADER, [card("u_dup", "35", "45")])

    def test_render_is_json_with_one_unit_per_line(self) -> None:
        out = variant.render({"id": "v1", "label": "V 1"}, {"a": [1, 2], "b": [3, 4]})
        self.assertEqual(json.loads(out), {"id": "v1", "label": "V 1", "units": {"a": [1, 2], "b": [3, 4]}})
        self.assertIn('\n    "a": [1,2],\n    "b": [3,4]\n', out)


if __name__ == "__main__":
    unittest.main()
