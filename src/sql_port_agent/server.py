"""The tools, as an MCP server: any MCP client can use them, and so does the agent in this repository.

The server holds a small database twice, once in Oracle's version and once in Spark's. A translation is compared on the
*visible* data only. The evals grade on other data that no tool ever shows.
"""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path

from mcp.server import MCPServer
from oracle2spark import bench
from oracle2spark.compare import difference
from oracle2spark.databases import BENCH, rows
from oracle2spark.engines import Oracle, QueryError, Spark

VISIBLE_SEED = 1
SHOW_ROWS = 8

server = MCPServer(
    "sql-port",
    instructions="Port Oracle SQL to Spark SQL. Write a translation, call compare, read what differs, and try again "
    "until it matches.",
)


@cache
def _spark() -> Spark:
    spark = Spark(threads=4)
    spark.load(BENCH, VISIBLE_SEED)
    return spark


@cache
def _oracle() -> Oracle:
    oracle = Oracle()
    oracle.load(BENCH, VISIBLE_SEED)
    return oracle


@cache
def _tasks() -> dict[str, bench.Task]:
    return {t.id: t for t in bench.tasks()}


_added: dict[str, str] = {}


def read_only(sql: str) -> str:
    """The query, or an error if it is anything but one SELECT."""
    body = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip().rstrip(";")
    if not re.match(r"\(?\s*(select|with)\b", body, re.I):
        raise QueryError("only a single SELECT (or WITH ... SELECT) can be run here")
    if ";" in re.sub(r"'(?:[^']|'')*'", "", body):
        raise QueryError("one statement at a time, please")
    return body


def table(result: list[tuple]) -> str:
    if not result:
        return "no rows"
    shown = [" | ".join("NULL" if v is None else str(v) for v in r) for r in result[:SHOW_ROWS]]
    return "\n".join(
        [f"{len(result)} rows" + (f", the first {SHOW_ROWS}:" if len(result) > SHOW_ROWS else ":"), *shown]
    )


@server.tool()
def tables() -> str:
    """List the tables with their Spark column types and one sample row each."""
    data = rows(BENCH, VISIBLE_SEED)
    lines = BENCH.describe().splitlines()
    return "\n".join(f"{line}\n  e.g. {data[t.name][0]}" for line, t in zip(lines, BENCH.tables, strict=True))


@server.tool()
def dialect_notes(question: str) -> str:
    """Look up how Oracle and Spark differ. Name the construct, for example 'ADD_MONTHS' or 'null order'."""
    found = search(question)
    return "\n\n".join(found) if found else "Nothing about that. Try the name of the Oracle function or clause."


@server.tool()
def run_spark(sql: str) -> str:
    """Run one Spark SQL query on the sample data and see its first rows, or the error."""
    try:
        return table(_spark().query(read_only(sql), BENCH, VISIBLE_SEED))
    except QueryError as ex:
        return f"ERROR: {ex}"


@server.tool()
def add_source(oracle_sql: str) -> str:
    """Register an Oracle query to port. Returns the source id that compare needs. Requires a running Oracle."""
    try:
        read_only(oracle_sql)
    except QueryError as ex:
        return f"ERROR: {ex}"
    name = f"q{len(_added) + 1}"
    _added[name] = oracle_sql
    return name


@server.tool()
def compare(source: str, spark_sql: str) -> str:
    """Run your Spark SQL and compare its rows with Oracle's for the source query. Says MATCH or what differs."""
    try:
        if source in _tasks():
            task = _tasks()[source]
            want, ordered = task.expected[VISIBLE_SEED], task.ordered
        elif source in _added:
            from oracle2spark.compare import is_ordered

            want, ordered = _oracle().query(_added[source], BENCH, VISIBLE_SEED), is_ordered(_added[source])
        else:
            return f"ERROR: no source called {source!r}"
        got = _spark().query(read_only(spark_sql), BENCH, VISIBLE_SEED)
    except QueryError as ex:
        return f"ERROR: {ex}"
    why = difference(want, got, ordered)
    return f"DIFFERENT: {why}" if why else f"MATCH: {len(got)} rows, all equal"


@cache
def _notes() -> list[tuple[str, frozenset[str], frozenset[str]]]:
    text = (Path(__file__).parent / "notes.md").read_text()
    out = []
    for part in re.split(r"^# ", text, flags=re.M)[1:]:
        title, body = part.split("\n", 1)
        out.append((f"{title}\n{body.strip()}", _words(title), _words(body)))
    return out


def _words(text: str) -> frozenset[str]:
    return frozenset(w.rstrip("s") for w in re.findall(r"[a-z_]{2,}|\|\||\(\+\)", text.lower())) - {
        "and",
        "the",
        "in",
        "of",
        "to",
        "on",
        "is",
    }


def search(question: str, top: int = 2) -> list[str]:
    """The best notes by shared words. Rare words and words in the title count more.

    Two dozen notes need no vector database.
    """
    asked = _words(question)
    notes = _notes()
    score = []
    for text, title, body in notes:
        points = 0.0
        for w in asked & (title | body):
            spread = sum(w in t or w in b for _, t, b in notes)
            points += (3 if w in title else 1) / spread
        score.append((points, text))
    return [t for s, t in sorted(score, key=lambda x: -x[0])[:top] if s > 0]


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()
