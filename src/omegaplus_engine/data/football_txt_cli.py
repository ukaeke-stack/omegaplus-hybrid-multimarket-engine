"""Command-line parser for one Football.TXT source file."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from omegaplus_engine.data.football_txt import match_to_dict, parse_football_txt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-parse-football-txt",
        description="Parse settled results from an OpenFootball Football.TXT file.",
    )
    parser.add_argument("--input", required=True, help="Path to the extracted Football.TXT file")
    parser.add_argument("--source-id", required=True, help="Registered source identifier")
    parser.add_argument("--source-path", help="Path within the upstream archive; defaults to input filename")
    parser.add_argument("--output", help="Optional JSON output path; stdout is always written")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = Path(args.input)
    try:
        source_text = input_path.read_text(encoding="utf-8-sig")
        report = parse_football_txt(
            source_text,
            source_id=args.source_id,
            source_path=args.source_path or input_path.name,
        )
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Football.TXT parsing failed: {exc}", file=sys.stderr)
        return 2

    payload = {
        "parser": "football_txt_v1",
        "competition": report.competition,
        "parsed_match_count": len(report.parsed_matches),
        "ignored_scoreless_or_unsettled_rows": report.ignored_scoreless_or_unsettled_rows,
        "date_rows": report.date_rows,
        "timezone_conversion": "not_performed",
        "matches": [match_to_dict(match) for match in report.parsed_matches],
    }
    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        try:
            Path(args.output).write_text(rendered, encoding="utf-8")
        except OSError as exc:
            print(f"Could not write parsed output: {exc}", file=sys.stderr)
            return 2
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
