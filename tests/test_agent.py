"""The loop with a scripted model in place of a real one. Tools, Spark and Oracle's recorded answers are real."""

import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from mcp import Client

from sql_port_agent.agent import port
from sql_port_agent.server import server

ORACLE = "SELECT customer_id, full_name || ' (' || nickname || ')' AS label FROM customers"
WRONG = "SELECT customer_id, concat(full_name, ' (', nickname, ')') AS label FROM customers"
RIGHT = "SELECT customer_id, concat(coalesce(full_name, ''), ' (', coalesce(nickname, ''), ')') AS label FROM customers"


class Call(NS):
    def model_dump(self, **_):
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.function.name, "arguments": self.function.arguments},
        }


def tool(name, **args):
    return Call(id="c1", function=NS(name=name, arguments=json.dumps(args)))


class Script:
    """Answers with the next line of the script and remembers what it was asked."""

    def __init__(self, *lines):
        self.lines, self.asked = list(lines), []
        self.chat = NS(completions=NS(create=self.create))

    async def create(self, **request):
        self.asked.append({**request, "messages": list(request["messages"])})
        line = self.lines.pop(0) if len(self.lines) > 1 else self.lines[0]
        message = NS(content=line, tool_calls=None) if isinstance(line, str) else NS(content="", tool_calls=[line])
        return NS(choices=[NS(message=message)], usage=NS(prompt_tokens=10, completion_tokens=5))


def run(llm, mode="full", **kw):
    async def go():
        async with Client(server) as tools:
            return await port("concat-null", ORACLE, tools, llm, mode, **kw)

    return asyncio.run(go())


def test_it_reads_the_difference_and_tries_again():
    llm = Script(
        tool("compare", source="concat-null", spark_sql=WRONG), tool("compare", source="concat-null", spark_sql=RIGHT)
    )
    p = run(llm)
    assert p.proven and p.stopped == "matched" and p.sql == RIGHT and len(p.steps) == 2
    assert llm.asked[1]["messages"][-1]["content"].startswith("DIFFERENT")


def test_an_answer_without_a_comparison_is_compared_anyway():
    llm = Script(f"```sql\n{WRONG}\n```", RIGHT)
    p = run(llm)
    assert p.proven and p.sql == RIGHT
    assert "Fix the query" in llm.asked[1]["messages"][-1]["content"]


def test_running_out_of_steps_is_not_proven():
    p = run(Script(tool("compare", source="concat-null", spark_sql=WRONG)), max_steps=3)
    assert not p.proven and p.stopped == "out of steps" and p.sql == WRONG and len(p.steps) == 3


def test_the_same_query_twice_gets_a_nudge_instead_of_the_same_result():
    again = tool("compare", source="concat-null", spark_sql=WRONG)
    p = run(Script(again, again, tool("compare", source="concat-null", spark_sql=RIGHT)))
    assert (
        p.steps[0].result.startswith("DIFFERENT")
        and p.steps[1].result.startswith("You already ran exactly this")
        and p.proven
    )


def test_prose_is_not_taken_for_a_query():
    llm = Script("I think the nulls are the problem.", RIGHT)
    p = run(llm)
    assert (
        p.proven
        and p.steps[0].tool == "answer"
        and llm.asked[1]["messages"][-1]["content"].startswith("That was not a query")
    )


def test_prose_at_the_end_does_not_replace_the_last_query():
    p = run(Script(tool("compare", source="concat-null", spark_sql=WRONG), "Sorry, I give up."), max_steps=1)
    assert not p.proven and p.sql == WRONG


def test_a_mistyped_source_id_cannot_borrow_another_match():
    p = run(Script(tool("compare", source="order-asc-nulls", spark_sql=RIGHT)))
    assert p.proven and p.steps[0].arguments["source"] == "concat-null"


def test_broken_arguments_and_unknown_tools_come_back_as_errors():
    bad = Call(id="c1", function=NS(name="compare", arguments="{oops"))
    p = run(Script(bad, tool("drop_everything"), RIGHT))
    assert p.proven
    assert "not valid JSON" in p.steps[0].result and "no tool" in p.steps[1].result


def test_once_mode_offers_no_tools_and_claims_nothing():
    llm = Script(RIGHT)
    p = run(llm, "once")
    assert p.sql == RIGHT and not p.proven and "tools" not in llm.asked[0]


@pytest.mark.parametrize(
    "mode, names", [("errors", {"run_spark"}), ("full", {"dialect_notes", "run_spark", "compare"})]
)
def test_each_mode_sees_only_its_tools(mode, names):
    llm = Script(RIGHT)
    run(llm, mode)
    assert {t["function"]["name"] for t in llm.asked[0]["tools"]} == names
