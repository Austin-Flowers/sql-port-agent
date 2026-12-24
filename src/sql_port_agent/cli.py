"""port-agent: serve the tools, port one query, or run the evals."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def serve(_: argparse.Namespace) -> int:
    from .server import main

    main()
    return 0


def port_one(a: argparse.Namespace) -> int:
    from mcp import Client

    from .agent import call, model_client, port
    from .server import server

    async def go():
        async with Client(server) as tools:
            sql = a.sql or sys.stdin.read()
            source = await call(tools, "add_source", {"oracle_sql": sql})
            return await port(source, sql, tools, model_client(), max_steps=a.max_steps)

    p = asyncio.run(go())
    for i, s in enumerate(p.steps, 1):
        print(f"{i}. {s.tool}: {s.result.splitlines()[0][:160]}", file=sys.stderr)
    verdict = "proven on the sample data" if p.proven else "NOT proven, review by hand"
    print(f"-- {verdict} ({len(p.steps)} steps, {p.seconds} s)")
    print(p.sql)
    return 0 if p.proven else 1


def evals(a: argparse.Namespace) -> int:
    from .evals import run

    r = run(
        a.mode, a.model, Path(a.out or ROOT / "results" / f"{a.name or a.mode}.json"), a.parallel, a.max_steps, a.only
    )
    print({k: v for k, v in r.items() if k != "runs"})
    return 0


def report(_: argparse.Namespace) -> int:
    from .report import build

    build(ROOT)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="port-agent", description=__doc__)
    sub = ap.add_subparsers(required=True)
    c = sub.add_parser("serve", help="the tools as an MCP server on standard input and output")
    c.set_defaults(fn=serve)
    c = sub.add_parser("port", help="port one Oracle query (needs Oracle and a model server)")
    c.add_argument("sql", nargs="?")
    c.add_argument("--max-steps", type=int, default=10)
    c.set_defaults(fn=port_one)
    c = sub.add_parser("eval", help="run the benchmark (needs a model server)")
    c.add_argument("mode", choices=["once", "errors", "no-notes", "full"])
    c.add_argument("--model", default="Qwen3.5-9B Q6_K", help="only a label for the results")
    c.add_argument("--name")
    c.add_argument("--out")
    c.add_argument("--parallel", type=int, default=4)
    c.add_argument("--max-steps", type=int, default=10)
    c.add_argument("--only", nargs="*")
    c.set_defaults(fn=evals)
    c = sub.add_parser("report", help="write the README's table and the run viewer's data from the results")
    c.set_defaults(fn=report)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
