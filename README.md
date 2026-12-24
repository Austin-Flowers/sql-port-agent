# sql-port-agent

An agent that ports Oracle SQL to Spark SQL **and proves each answer by running it**. A 9-billion-parameter open model on
one consumer graphics card, a few tools over [MCP](https://modelcontextprotocol.io), and evals on data the agent never sees.

[![ci](https://github.com/Austin-Flowers/sql-port-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Austin-Flowers/sql-port-agent/actions/workflows/ci.yml)
**[Watch all 105 runs, step by step](https://austin-flowers.github.io/sql-port-agent/)**

[![The run viewer: a list of queries, and each attempt of the agent with the rows that differed](docs/viewer.png)](https://austin-flowers.github.io/sql-port-agent/)

## Results

105 queries from [oracle2spark](https://github.com/Austin-Flowers/oracle2spark), each built around a real difference between the
two databases. The same model, Qwen3.5 9B, with more and more tools:

<!-- results -->
| The model gets | Right | Wrong without saying so | Known to have failed | Tool calls per query | Seconds per query |
|---|--:|--:|--:|--:|--:|
| One answer, no tools | 46 of 105 | 31 | 28 | 0.0 | 2 |
| + can run its query in Spark | 55 of 105 | 43 | 7 | 2.8 | 7 |
| + can compare rows with Oracle | 81 of 105 | 0 | 24 | 4.4 | 24 |
| **+ can look up dialect notes** | **91 to 92 of 105** | **0** | **13 to 14** | **4.3** | **16** |

The last row is three runs, the others one. Seconds are with four queries at a time.
<!-- /results -->

- **Letting it fix error messages is not enough.** More queries run, and more of them are quietly wrong than before.
  An error message only teaches the model to write something Spark accepts.
- **Comparing rows is what works.** "Expected NULL, got 'Dev ()' in row 3" is something a small model can act on.
- **It knows when it failed.** An answer counts as proven only after a comparison matched. In four full runs it called 369 answers proven, and all 369 were also right on the hidden data.
- **So trying again is safe.** Different queries fail in different runs. 101 of the 105 were proven in at least one of the three runs in the table.
- For scale: the usual translation library gets 50 of the same 105 right, and is silently wrong on 29.

## How it works

```mermaid
flowchart LR
    Q[Oracle query] --> A((agent loop<br>10 steps at most))
    A <-->|chat completions API| M[Qwen3.5 9B<br>llama.cpp, local]
    A <-->|MCP| T[tools]
    subgraph T[MCP server]
        N[dialect_notes]
        S[run_spark]
        C[compare]
    end
    C -->|MATCH| P[proven]
    C -->|DIFFERENT: which rows| A
    A -->|budget spent| H[not proven:<br>goes to a person]
    P --> G{{graded on hidden data}}
```

| File | |
|---|---|
| [`server.py`](src/sql_port_agent/server.py) | The tools as an MCP server. Works with any MCP client, not only this agent |
| [`agent.py`](src/sql_port_agent/agent.py) | The loop, in one function: budget, repeated calls, prose where a query should be |
| [`notes.md`](src/sql_port_agent/notes.md) | What differs between the two dialects, two dozen short notes |
| [`evals.py`](src/sql_port_agent/evals.py) | Runs the benchmark and grades it on both datasets, the visible and the hidden one |
| [`results/`](results) | Every run with every step |

## Run it

The evals need [uv](https://docs.astral.sh/uv/), Java 17 or later, and any server with a chat completions API. No Oracle: its answers are recorded.

```bash
uv sync
llama-server -m Qwen3.5-9B-Q6_K.gguf --port 8098 -ngl 99 -np 4 -c 65536 --jinja
uv run port-agent eval full        # about eight minutes on an RTX 5070 Ti
uv run pytest                      # the loop with a scripted model, the tools with a real Spark
```

`PORT_AGENT_URL` and `PORT_AGENT_KEY` point it at another server. To port your own query, start Oracle as described in oracle2spark:

```bash
uv run port-agent port "SELECT customer_id, NVL(nickname, '-') FROM customers WHERE ROWNUM <= 3"
```

To use the tools from an editor or assistant that speaks MCP, add this to its configuration:

```json
{ "mcpServers": { "sql-port": { "command": "uv", "args": ["run", "--directory", "/path/to/sql-port-agent", "port-agent", "serve"] } } }
```

## Decisions

**The harness decides, not the model.** If the model answers without comparing, the harness compares. If it names the wrong query id, the harness
corrects it. "Proven" is set in one place and only by a match.

**Feedback on one dataset, grades on two.** The tools show rows from one seed only. A query fitted to those rows would fail on the hidden ones.

**One run proves little.** The first version got 95 right. Its traces showed two faults of mine: the model repeated an identical query until the budget was gone, and
a sentence at the end was graded as SQL. I fixed both and got 92, 91 and 91 in three runs. The fixes make the traces cleaner. They did not raise the score, and with a single
run I could have believed either story. Even at temperature 0 the runs differ, because the server computes four requests at once.

**No framework, no vector database.** The loop is a hundred lines that can be read and tested. Two dozen notes are found by counting shared words.

**Only SELECT.** The tools refuse everything else, several statements at once, and cut long results.

## Limits

- "Proven" means the rows matched on sample data. That is acceptance testing, not a mathematical proof, and only as good as the data. This data is made to be awkward.
- I wrote the notes and the benchmark, so the notes fit it well. The row without notes shows how much of the result depends on them.
- The harness was changed after looking at failures on this same benchmark. Three runs of the full agent and one of each other row is enough to see the big differences, not small ones.
- Queries, not whole procedures, on small tables. Speed on large ones is not measured.
- Porting your own query needs both databases to hold the same data.

Model: [Qwen3.5 9B](https://huggingface.co/Qwen/Qwen3.5-9B) (Apache 2.0), 6-bit [GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF). Code: MIT.
