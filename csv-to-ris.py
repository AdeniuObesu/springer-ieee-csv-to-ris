#!/usr/bin/env python3
"""
CSV to RIS Converter for Covidence Systematic Review Imports
============================================================
Supports exports from:
  - Springer Nature Link
  - IEEE Xplore
  - Generic / other databases (best-effort mapping)

Usage:
  python csv_to_ris.py --input <file.csv> --source springer --output <file.ris>
  python csv_to_ris.py --input <file.csv> --source ieee    --output <file.ris>
  python csv_to_ris.py --input <file.csv> --source auto    --output <file.ris>

Arguments:
  --input    Path to the input CSV file
  --source   Source database: springer | ieee | auto  (default: auto)
  --output   Path for the output RIS file (default: output.ris)
  --verbose  Print a summary of mapped fields per record
"""

import csv
import re
import sys
import argparse
from pathlib import Path
from datetime import datetime


# ---------------------------------------------------------------------------
# Field mappings  (CSV column name → RIS tag)
# Each database section maps its known column headers to canonical RIS tags.
# Keys are lowercased + stripped for fuzzy matching.
# ---------------------------------------------------------------------------

SPRINGER_FIELD_MAP = {
    # Title  — Springer uses "Item Title" for the article title
    "item title":           "TI",
    "title":                "TI",
    # Authors
    "authors":              "AU",
    "author":               "AU",
    # Publication / journal  — "Publication Title" is the journal/book name
    "publication title":    "JO",
    "journal":              "JO",
    # Book series — map to T2 (secondary title), NOT JO
    "book series title":    "T2",
    "series title":         "T2",
    "book title":           "BT",
    # Year
    "publication year":     "PY",
    "year":                 "PY",
    # Volume / issue  — Springer uses "Journal Volume" / "Journal Issue"
    "journal volume":       "VL",
    "volume":               "VL",
    "journal issue":        "IS",
    "number":               "IS",
    "issue":                "IS",
    # Pages
    "start page":           "SP",
    "end page":             "EP",
    "pages":                "SP",        # handled specially below
    # Identifiers  — Springer uses "Item DOI"
    "item doi":             "DO",
    "doi":                  "DO",
    "url":                  "UR",
    "isbn":                 "SN",
    "issn":                 "SN",
    # Abstract / keywords
    "abstract":             "AB",
    "keywords":             "KW",
    "keyword":              "KW",
    # Publisher
    "publisher":            "PB",
    # Document type
    "content type":         "TY_HINT",  # used to infer RIS TY tag
    "item type":            "TY_HINT",
    "document type":        "TY_HINT",
    # Language
    "language":             "LA",
}

IEEE_FIELD_MAP = {
    # Title  — IEEE uses "Document Title"
    "document title":       "TI",
    "title":                "TI",
    # Authors
    "authors":              "AU",
    "author names":         "AU",
    # Journal / conference
    "publication title":    "JO",
    "journal":              "JO",
    "conference name":      "C1",
    # Year
    "publication year":     "PY",
    "year":                 "PY",
    # Volume / issue  — IEEE uses plain "Volume" / "Issue"
    "volume":               "VL",
    "issue":                "IS",
    # Pages  — IEEE uses "Start Page" / "End Page" as separate columns
    "start page":           "SP",
    "end page":             "EP",
    "article start page":   "SP",
    "article end page":     "EP",
    "page(s)":              "SP",        # handled specially below
    "pages":                "SP",
    # Identifiers
    "doi":                  "DO",
    "pdf link":             "UR",
    "document identifier":  "AN",
    "isbns":                "SN",
    "isbn":                 "SN",
    "issn":                 "SN",
    # Abstract / keywords
    "abstract":             "AB",
    "author keywords":      "KW",
    "ieee terms":           "KW",
    "mesh_terms":           "KW",
    "controlled terms":     "KW",
    "mesh terms":           "KW",
    # Publisher
    "publisher":            "PB",
    # Document type
    "document type":        "TY_HINT",
    "content type":         "TY_HINT",
    # Informational fields → notes
    "article citation count":  "N1",
    "funding information":     "N1",
    # Dates
    "online date":          "Y2",
    "issue date":           "Y2",
    # Language
    "language":             "LA",
    # Intentionally ignored (no useful RIS mapping)
    # "author affiliations", "date added to xplore", "patent citation count",
    # "reference count", "license", "meeting date"
}

# Merged fallback used when source=auto or unknown columns appear
GENERIC_FIELD_MAP = {**SPRINGER_FIELD_MAP, **IEEE_FIELD_MAP}


# ---------------------------------------------------------------------------
# Document-type inference  →  RIS TY tag
# ---------------------------------------------------------------------------

def infer_ris_type(hint: str) -> str:
    """Map a free-text document-type hint to a RIS TY tag."""
    h = hint.lower()
    if any(k in h for k in ("journal", "article", "periodical", "transactions",
                             "letters", "magazine", "review")):
        return "JOUR"
    if any(k in h for k in ("conference", "proceedings", "symposium", "workshop",
                             "congress", "paper", "icc ", "icse", "cvpr", "nips",
                             "aaai", "iccv", "eccv")):
        return "CONF"
    if any(k in h for k in ("book chapter", "chapter", "incollection")):
        return "CHAP"
    if any(k in h for k in ("book", "monograph", "reference work")):
        return "BOOK"
    if any(k in h for k in ("thesis", "dissertation")):
        return "THES"
    if any(k in h for k in ("report", "technical")):
        return "RPRT"
    if "patent" in h:
        return "PAT"
    return "GEN"   # Covidence accepts GEN as a safe default


# ---------------------------------------------------------------------------
# Author normalisation
# ---------------------------------------------------------------------------

def split_authors(raw: str) -> list[str]:
    """
    Split an author string into individual names.
    Handles:
      - Semicolon-separated  (IEEE)
      - Comma-then-space-separated  (Springer sometimes)
      - 'Lastname, First; Lastname2, First2'
    """
    raw = raw.strip()
    if not raw:
        return []

    # Prefer semicolons as the primary delimiter
    if ";" in raw:
        parts = [p.strip() for p in raw.split(";") if p.strip()]
    else:
        # Comma-only: tricky because "Last, First, Last2, First2" is ambiguous.
        # Heuristic: if every other comma-token looks like an initial/short name
        # alternate Last/First pattern — just return whole string as one author.
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        # If we only got two tokens treat it as "Last, First"
        if len(parts) == 2:
            return [raw.strip()]
        # Otherwise assume each token is a separate full name
    return parts


# ---------------------------------------------------------------------------
# Page range handling
# ---------------------------------------------------------------------------

def parse_pages(value: str):
    """
    Return (start, end) strings from a page range like '123-145', '123–145',
    or a bare '123'.  Either may be None.
    """
    value = value.strip().replace("–", "-").replace("—", "-")
    if "-" in value:
        parts = value.split("-", 1)
        return parts[0].strip(), parts[1].strip()
    return value, None


# ---------------------------------------------------------------------------
# Core conversion
# ---------------------------------------------------------------------------

def normalise_key(k: str) -> str:
    return k.strip().lower()


def detect_source(headers: list[str]) -> str:
    """Guess the database from column headers."""
    lh = [h.lower() for h in headers]
    springer_signals = {"item title", "content type", "start page"}
    ieee_signals = {"document title", "ieee terms", "article citation count", "pdf link"}
    s_score = sum(1 for s in springer_signals if s in lh)
    i_score = sum(1 for s in ieee_signals if s in lh)
    if i_score > s_score:
        return "ieee"
    if s_score > 0:
        return "springer"
    return "generic"


def build_ris_record(row: dict, field_map: dict, verbose: bool = False) -> str:
    """Convert one CSV row dict into a RIS-formatted string block."""
    ris_fields: dict[str, list[str]] = {}
    ty_hint = ""
    seen_pages = False   # guard against double-mapping page range

    for raw_key, value in row.items():
        value = value.strip()
        if not value:
            continue

        key = normalise_key(raw_key)
        tag = field_map.get(key)

        if tag is None:
            # Try a partial / fuzzy match as last resort
            for map_key, map_tag in field_map.items():
                if map_key in key or key in map_key:
                    tag = map_tag
                    break

        if tag is None:
            continue   # unmapped column — skip silently

        if tag == "TY_HINT":
            ty_hint = value
            continue

        if tag == "AU":
            authors = split_authors(value)
            ris_fields.setdefault("AU", []).extend(authors)
            continue

        if tag == "KW":
            # Split keywords on semicolons or commas
            sep = ";" if ";" in value else ","
            kws = [k.strip() for k in value.split(sep) if k.strip()]
            ris_fields.setdefault("KW", []).extend(kws)
            continue

        # Page range: only parse as a range when the *source column* looks like
        # a combined "pages" field (e.g. "page(s)" or "pages").
        # If the column is explicitly "start page" or "end page" it maps cleanly.
        if tag == "SP" and not seen_pages:
            combined_keys = {"pages", "page(s)"}
            if normalise_key(raw_key) in combined_keys:
                start, end = parse_pages(value)
                if start:
                    ris_fields.setdefault("SP", []).append(start)
                if end:
                    ris_fields.setdefault("EP", []).append(end)
            else:
                # It's a dedicated start-page column — map directly
                ris_fields.setdefault("SP", []).append(value)
            seen_pages = True
            continue

        if tag == "EP":
            ris_fields.setdefault("EP", []).append(value)
            continue

        # DOI cleaning — strip URL prefix if present
        if tag == "DO":
            value = re.sub(r"^https?://(dx\.)?doi\.org/", "", value)

        ris_fields.setdefault(tag, []).append(value)

    # Determine record type
    # If no TY_HINT from a dedicated column, try inferring from the journal/publication title
    if not ty_hint:
        pub_title = " ".join(ris_fields.get("JO", []))
        ty_hint = pub_title  # infer_ris_type will parse it
    ty = infer_ris_type(ty_hint) if ty_hint else "GEN"

    if verbose:
        print(f"  TY={ty}  title={ris_fields.get('TI', ['?'])[0][:60]}")

    # Assemble RIS block
    lines = [f"TY  - {ty}"]

    # Preferred tag order for readability
    order = ["TI", "AU", "PY", "JO", "BT", "T2", "C1",
             "VL", "IS", "SP", "EP", "SN", "DO", "UR",
             "AB", "KW", "PB", "LA", "AN", "N1"]
    emitted = set()

    for tag in order:
        if tag not in ris_fields:
            continue
        emitted.add(tag)
        for val in ris_fields[tag]:
            # PY: Covidence wants YYYY
            if tag == "PY":
                m = re.search(r"\d{4}", val)
                val = m.group() if m else val
            lines.append(f"{tag}  - {val}")

    # Emit any remaining tags not in the preferred order
    for tag, vals in ris_fields.items():
        if tag in emitted:
            continue
        for val in vals:
            lines.append(f"{tag}  - {val}")

    lines.append("ER  - ")
    lines.append("")   # blank line between records
    return "\n".join(lines)


def convert(input_path: Path, output_path: Path,
            source: str = "auto", verbose: bool = False) -> int:
    """
    Read the CSV and write a RIS file.
    Returns the number of records written.
    """
    with open(input_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        if not headers:
            print("ERROR: No headers found in CSV.", file=sys.stderr)
            sys.exit(1)

        # Choose field map
        if source == "springer":
            field_map = SPRINGER_FIELD_MAP
        elif source == "ieee":
            field_map = IEEE_FIELD_MAP
        else:
            detected = detect_source(headers)
            field_map = SPRINGER_FIELD_MAP if detected == "springer" \
                        else IEEE_FIELD_MAP if detected == "ieee" \
                        else GENERIC_FIELD_MAP
            print(f"[auto-detect] Source identified as: {detected}")

        records = list(reader)

    if not records:
        print("WARNING: CSV contains headers but no data rows.", file=sys.stderr)
        return 0

    with open(output_path, "w", encoding="utf-8") as out:
        out.write(f"# Generated by csv_to_ris.py on {datetime.now().isoformat()}\n")
        out.write(f"# Source: {input_path.name}  |  Records: {len(records)}\n\n")

        count = 0
        for i, row in enumerate(records, start=1):
            if verbose:
                print(f"Record {i}/{len(records)}")
            block = build_ris_record(row, field_map, verbose=verbose)
            out.write(block + "\n")
            count += 1

    return count


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Convert a CSV export from Springer Nature Link or IEEE Xplore "
                    "to a RIS file ready for import into Covidence.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--input",   required=True, help="Path to input CSV file")
    parser.add_argument("--output",  default="output.ris", help="Path to output RIS file (default: output.ris)")
    parser.add_argument(
        "--source",
        choices=["springer", "ieee", "auto"],
        default="auto",
        help="Source database (default: auto-detect)"
    )
    parser.add_argument("--verbose", action="store_true", help="Print per-record mapping summary")

    args = parser.parse_args()

    input_path  = Path(args.input)
    output_path = Path(args.output)

    if not input_path.exists():
        print(f"ERROR: Input file not found: {input_path}", file=sys.stderr)
        sys.exit(1)

    print(f"Input  : {input_path}")
    print(f"Output : {output_path}")
    print(f"Source : {args.source}")
    print()

    count = convert(input_path, output_path, source=args.source, verbose=args.verbose)

    print(f"\n✓ Done — {count} record(s) written to {output_path}")
    print(f"  You can now import this file into Covidence via:")
    print(f"  Studies → Import references → Upload RIS file")


if __name__ == "__main__":
    main()