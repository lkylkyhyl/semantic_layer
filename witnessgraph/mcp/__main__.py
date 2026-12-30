import argparse
import json
from pathlib import Path
import sys

from .server import Server
from .semantics import bind_tables


def main():
    parser = argparse.ArgumentParser(description="Serve one read-only WitnessGraph contract over MCP stdio.")
    parser.add_argument("--contract", type=Path, required=True, help="released wg-contract-1 JSON file")
    parser.add_argument("--table-map", type=json.loads, help="JSON mapping packaged source names to SQL tables")
    args = parser.parse_args()
    contract = json.loads(args.contract.read_bytes())
    if args.table_map is not None:
        contract = bind_tables(contract, args.table_map)
    server = Server(contract)
    server.serve(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
