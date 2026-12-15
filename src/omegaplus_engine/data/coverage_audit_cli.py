"""CLI for auditing competition and source-coverage registry declarations."""
from __future__ import annotations
import argparse
import json
import sys
from omegaplus_engine.data.coverage_audit import audit_coverage_registries

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omegaplus-audit-coverage", description="Check competition/source coverage registry consistency.")
    parser.add_argument("--inventory", required=True, help="Competition inventory JSON")
    parser.add_argument("--coverage", required=True, help="Source coverage JSON")
    parser.add_argument("--sources", required=True, help="Registered data sources JSON")
    parser.add_argument("--output", help="Optional path for JSON audit report")
    return parser

def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = audit_coverage_registries(args.inventory, args.coverage, args.sources)
    except (OSError, ValueError, TypeError) as exc:
        print(f"Coverage audit failed: {exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\\n"
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as handle:
                handle.write(rendered)
        except OSError as exc:
            print(f"Could not write audit report: {exc}", file=sys.stderr)
            return 2
    print(rendered, end="")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
