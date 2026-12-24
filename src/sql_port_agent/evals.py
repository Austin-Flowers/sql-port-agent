"""Run the agent on the whole benchmark and grade it on data its tools never showed."""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from pathlib import Path

from mcp import Client
from oracle2spark import bench
from oracle2spark.engines import Spark

from .agent import TOOLS, Port, model_client, port
from .server import server


async def _run(mode: str, parallel: int, max_steps: int, only: list[str] | None) -> list[tuple[bench.Task, Port]]:
    gate, llm = asyncio.Semaphore(parallel), model_client()
    async with Client(server) as tools:

        async def one(t: bench.Task) -> tuple[bench.Task, Port]:
            async with gate:
                try:
                    p = await port(t.id, t.oracle, tools, llm, mode, max_steps)
                except Exception as ex:  # one broken run must not lose the other hundred
                    p = Port(t.id, stopped=f"{type(ex).__name__}: {str(ex)[:200]}")
                word = "proven" if p.proven else "unproven"
                print(f"{t.id:24} {word:9} {len(p.steps):2} steps {p.seconds:6.1f}s  {p.stopped}", flush=True)
                return t, p

        return await asyncio.gather(*(one(t) for t in bench.tasks() if not only or t.id in only))


def run(
    mode: str, model: str, out: Path, parallel: int = 4, max_steps: int = 10, only: list[str] | None = None
) -> dict:
    start = time.time()
    done = asyncio.run(_run(mode, parallel, max_steps, only))
    spark = Spark()
    graded = [(t, p, bench.grade(t, p.sql or "-- no answer", spark)) for t, p in done]
    n = Counter(v.outcome for _, _, v in graded)
    proven = [v for _, p, v in graded if p.proven]
    quiet = sum(v.outcome == "wrong" and not ("compare" in TOOLS[mode] and not p.proven) for _, p, v in graded)
    result = {
        "mode": mode,
        "model": model,
        "tasks": len(graded),
        "right": n["right"],
        "wrong": n["wrong"],
        "error": n["error"],
        "proven": len(proven),
        "proven_and_right": sum(v.outcome == "right" for v in proven),
        "silently_wrong": quiet,
        "steps": sum(len(p.steps) for _, p, _ in graded),
        "tokens_in": sum(p.tokens_in for _, p, _ in graded),
        "tokens_out": sum(p.tokens_out for _, p, _ in graded),
        "wall_seconds": round(time.time() - start),
        "max_steps": max_steps,
        "parallel": parallel,
        "runs": [
            {
                "topic": t.topic,
                "trap": t.trap,
                "oracle": t.oracle,
                "outcome": v.outcome,
                "detail": v.detail,
                **p.as_dict(),
            }
            for t, p, v in graded
        ],
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1))
    return result
