"""The agent: a model, a few tools, a step budget, and one rule.

It never calls an answer proven unless a comparison said so.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field

from mcp import Client
from openai import AsyncOpenAI
from oracle2spark.databases import BENCH
from oracle2spark.translate import clean

SYSTEM = """You port Oracle SQL to Spark SQL (version 4.3). The Spark query must return exactly the rows Oracle returns.

{how}

Oracle DATE columns are TIMESTAMP_NTZ in Spark. The tables:
{tables}"""

HOW = {
    "once": "Answer with one Spark SQL query and nothing else.",
    "errors": "Write a translation and run it with run_spark. Fix errors. "
    "When it runs and looks right, answer with the query and nothing else.",
    "no-notes": "Work like this: write a translation and call compare. If it says DIFFERENT or ERROR, find the cause "
    "and call compare again with a better query. Stop when it says MATCH.",
    "full": "Work like this: look up the constructs you are unsure of with dialect_notes, write a translation, and "
    "call compare. If it says DIFFERENT or ERROR, find the cause and call compare again with a better query. "
    "Stop when it says MATCH.",
}
REPEATED = (
    "You already ran exactly this and the result will not change. Do something else: {notes}"
    "test one expression on its own with run_spark, or write the query in a different way."
)
NOT_SQL = "That was not a query. Call compare with only the Spark SQL, or answer with only the Spark SQL."
TOOLS = {
    "once": (),
    "errors": ("run_spark",),
    "no-notes": ("run_spark", "compare"),
    "full": ("dialect_notes", "run_spark", "compare"),
}


@dataclass
class Step:
    tool: str
    arguments: dict
    result: str
    said: str = ""


@dataclass
class Port:
    """What came out, and how it got there."""

    source: str
    sql: str = ""
    proven: bool = False  # compare said MATCH for exactly this query
    steps: list[Step] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    stopped: str = ""  # matched, answered, out of steps, or the error that ended it

    def as_dict(self) -> dict:
        return asdict(self)


def model_client() -> AsyncOpenAI:
    """Any server that speaks the chat completions API. The default is a llama.cpp server on this machine."""
    return AsyncOpenAI(
        base_url=os.environ.get("PORT_AGENT_URL", "http://127.0.0.1:8098/v1"),
        api_key=os.environ.get("PORT_AGENT_KEY", "local"),
        timeout=600,
    )


async def port(
    source: str,
    oracle_sql: str,
    tools: Client,
    llm: AsyncOpenAI,
    mode: str = "full",
    max_steps: int = 10,
    model: str = "local",
) -> Port:
    out, start = Port(source), time.time()
    allowed = TOOLS[mode]
    specs = [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
        for t in (await tools.list_tools()).tools
        if t.name in allowed
    ]
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM.format(how=HOW[mode], tables=BENCH.describe())},
        {
            "role": "user",
            "content": (f"Source id: {source}\n" if "compare" in allowed else "") + f"Oracle SQL:\n{oracle_sql}",
        },
    ]
    tried: set[tuple[str, str]] = set()
    while True:
        spent = len(out.steps) >= max_steps
        reply = await llm.chat.completions.create(
            model=model,
            messages=messages,
            temperature=0,
            max_tokens=1500,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            **({"tools": specs} if specs and not spent else {}),
        )
        if reply.usage:
            out.tokens_in += reply.usage.prompt_tokens
            out.tokens_out += reply.usage.completion_tokens
        msg = reply.choices[0].message
        if spent or not msg.tool_calls:  # with the budget gone, a model that still asks for tools gets none
            answer = clean(msg.content or "")
            is_query = answer.lower().startswith(("select", "with"))
            if "compare" not in allowed or spent:
                out.sql = answer if is_query or not out.sql else out.sql
                out.stopped = "out of steps" if spent else "answered"
                break
            if not is_query:
                out.steps.append(Step("answer", {}, NOT_SQL, answer))
                messages += [{"role": "assistant", "content": msg.content or ""}, {"role": "user", "content": NOT_SQL}]
                continue
            # An answer that was never compared is only a claim. Compare it now and carry on if it is wrong.
            verdict = await call(tools, "compare", {"source": source, "spark_sql": answer})
            out.steps.append(
                Step("compare", {"source": source, "spark_sql": answer}, verdict, "(checked by the harness)")
            )
            out.sql = answer
            if verdict.startswith("MATCH"):
                out.proven, out.stopped = True, "matched"
                break
            messages += [
                {"role": "assistant", "content": msg.content or ""},
                {"role": "user", "content": f"compare says: {verdict}\nFix the query."},
            ]
            continue
        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [c.model_dump(exclude_none=True) for c in msg.tool_calls],
            }
        )
        for c in msg.tool_calls:
            try:
                args = json.loads(c.function.arguments or "{}")
                if c.function.name == "compare":
                    args["source"] = source  # a mistyped id must not end up comparing with another query
                this = (c.function.name, json.dumps(args, sort_keys=True))
                if c.function.name not in allowed:
                    result = f"ERROR: there is no tool {c.function.name}"
                elif this in tried:
                    notes = "look up the construct with dialect_notes, " if "dialect_notes" in allowed else ""
                    result = REPEATED.format(notes=notes)
                else:
                    tried.add(this)
                    result = await call(tools, c.function.name, args)
            except json.JSONDecodeError as ex:
                args, result = {}, f"ERROR: the arguments are not valid JSON: {ex}"
            out.steps.append(Step(c.function.name, args, result, msg.content or ""))
            messages.append({"role": "tool", "tool_call_id": c.id, "content": result})
            if c.function.name == "compare" or mode == "errors":  # run_spark is also used for probing
                out.sql = args.get("spark_sql") or args.get("sql") or out.sql
            if c.function.name == "compare" and result.startswith("MATCH"):
                out.proven, out.stopped = True, "matched"
                break
        if out.proven:
            break
    out.seconds = round(time.time() - start, 1)
    return out


async def call(tools: Client, name: str, args: dict) -> str:
    r = await tools.call_tool(name, args)
    return "\n".join(c.text for c in r.content if c.type == "text")
