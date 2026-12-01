"""Generate the CDM 5.4 concept-column domain table from the pinned specification."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "tests/fixtures/cdm_5_4_3/OMOP_CDMv5.4_Field_Level.csv"
SHA256 = "2b763c7a2aeb309372c1564350939551531318e2078fd4443e03b2741e79b77c"
OUTPUT = ROOT / "src/omop_semantics/schema/instances/cdm_column_domains.json"


def render() -> str:
    if hashlib.sha256(SPEC.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"SHA-256 mismatch for {SPEC}")
    tables: dict[str, dict[str, list[str]]] = {}
    with SPEC.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            domain = row["fkDomain"].strip()
            if row["fkTableName"].strip().upper() != "CONCEPT" or domain in ("", "NA"):
                continue
            table = tables.setdefault(row["cdmTableName"].strip().lower(), {})
            column = row["cdmFieldName"].strip().lower()
            if column in table:
                raise ValueError(f"Duplicate CDM field {row['cdmTableName']}.{column}")
            table[column] = [name.strip() for name in domain.split(",")]
    return json.dumps(tables, sort_keys=True, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    rendered = render()
    if check:
        if not OUTPUT.is_file() or OUTPUT.read_text(encoding="utf-8") != rendered:
            parser.exit(1, f"{OUTPUT} is stale. Run {Path(__file__).name}.\n")
    else:
        OUTPUT.write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    main()
