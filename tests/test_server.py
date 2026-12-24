import asyncio

import pytest
from mcp import Client
from oracle2spark import bench
from oracle2spark.engines import QueryError

from sql_port_agent.server import read_only, search, server, table


def ask(name, **args):
    async def go():
        async with Client(server) as c:
            return (await c.call_tool(name, args)).content[0].text

    return asyncio.run(go())


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE customers",
        "INSERT INTO t VALUES (1)",
        "SELECT 1; DROP TABLE customers",
        "",
        "-- SELECT\nDELETE FROM t",
    ],
)
def test_only_one_select_gets_through(sql):
    with pytest.raises(QueryError):
        read_only(sql)


def test_a_semicolon_in_a_text_is_fine():
    assert read_only("SELECT ';' AS x;") == "SELECT ';' AS x"
    assert read_only("/* why */ WITH a AS (SELECT 1) SELECT * FROM a").startswith("WITH")


def test_compare_says_match_different_or_error():
    good = next(t for t in bench.tasks() if t.id == "date-hours").spark
    assert ask("compare", source="date-hours", spark_sql=good).startswith("MATCH")
    assert ask("compare", source="date-hours", spark_sql="SELECT 'OPEN', 1").startswith("DIFFERENT")
    assert ask("compare", source="date-hours", spark_sql="SELECT nope").startswith("ERROR")
    assert "no source" in ask("compare", source="nope", spark_sql="SELECT 1")


def test_run_spark_shows_rows_and_errors():
    assert ask("run_spark", sql="SELECT count(*) FROM meters") == "1 rows:\n40"
    assert ask("run_spark", sql="DROP VIEW meters").startswith("ERROR")


def test_long_results_are_cut():
    text = table([(i, None) for i in range(50)])
    assert text.startswith("50 rows, the first 8") and text.count("\n") == 8 and "NULL" in text


@pytest.mark.parametrize(
    "question, title",
    [
        ("ADD_MONTHS end of month", "ADD_MONTHS"),
        ("CONNECT BY PRIOR", "CONNECT BY"),
        ("null order in ORDER BY", "ORDER BY"),
        ("GREATEST", "GREATEST"),
        ("(+)", "Outer joins"),
    ],
)
def test_notes_are_found(question, title):
    assert title in search(question)[0].splitlines()[0]


def test_tables_lists_every_table_with_a_sample():
    text = ask("tables")
    assert "work_orders(" in text and text.count("e.g.") == 5
