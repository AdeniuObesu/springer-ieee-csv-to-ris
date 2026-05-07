# CSV to RIS Converter — Springer & IEEE for Systematic Literature Reviews

A command-line tool that converts CSV exports from **Springer Nature Link** and **IEEE Xplore** into **RIS format**, ready for import into systematic review tools like [Covidence](https://www.covidence.org/).

## Purpose

When conducting a systematic literature review (SLR), researchers typically export search results from academic databases as CSV files. Most SLR management tools (e.g., Covidence) require references in RIS format. This tool bridges that gap — taking the raw CSV export from Springer or IEEE and producing a clean, standards-compliant `.ris` file.

## Supported Databases

| Database | Export Format | Auto-detected |
|---|---|---|
| Springer Nature Link | CSV | Yes |
| IEEE Xplore | CSV | Yes |
| Generic / Other | CSV (best-effort mapping) | Yes |

## Installation

No external dependencies — uses Python standard library only.

**Requires:** Python 3.10+

```bash
git clone https://github.com/AdeniuObesu/springer-ieee-csv-to-ris.git
cd springer-ieee-csv-to-ris
```

## Usage

```bash
# Auto-detect source database (recommended)
python csv-to-ris.py --input results.csv --output references.ris

# Explicitly specify Springer
python csv-to-ris.py --input springer_export.csv --source springer --output springer.ris

# Explicitly specify IEEE
python csv-to-ris.py --input ieee_export.csv --source ieee --output ieee.ris

# Verbose mode — prints a per-record mapping summary
python csv-to-ris.py --input results.csv --source auto --output references.ris --verbose
```

### Arguments

| Argument | Required | Default | Description |
|---|---|---|---|
| `--input` | Yes | — | Path to the input CSV file |
| `--source` | No | `auto` | Source database: `springer`, `ieee`, or `auto` |
| `--output` | No | `output.ris` | Path for the output RIS file |
| `--verbose` | No | off | Print a per-record field mapping summary |

## How to Export CSVs

**Springer Nature Link**
1. Run your search on [link.springer.com](https://link.springer.com)
2. Select results → click **Download search results** → choose **CSV**

**IEEE Xplore**
1. Run your search on [ieeexplore.ieee.org](https://ieeexplore.ieee.org)
2. Select results → click **Export** → choose **CSV**

## Importing into Covidence

After conversion, import the `.ris` file into Covidence:

1. Open your review in Covidence
2. Go to **Studies** → **Import references**
3. Click **Upload RIS file** and select the generated file

## Mapped Fields

The converter maps all standard bibliographic fields including title, authors, year, journal/conference, volume, issue, pages, DOI, URL, abstract, keywords, publisher, and language. Document type (`TY`) is automatically inferred from the content type hint in the export.

## License

MIT
