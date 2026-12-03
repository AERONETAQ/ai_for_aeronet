"""Test of the harness on this branch, WITHOUT a model call and WITHOUT the AERONET data.

    python tests/test_changes.py                   (about 3 minutes; needs Docker)
    python tests/test_changes.py --windows-path    on Linux or a Mac: talk to the sandbox the way a Windows machine does

Runs on Linux, Mac and Windows. On Windows the checks that need a link made by the sandbox are left out.

- The model is a fake one (Pydantic AI's FunctionModel): a small Python function plays the model's part, so no
  request leaves this machine and nothing is billed.
- The sandbox is the real one (docker, the image of sandbox/).
- The tables are the dummy ones of tests/make_dummy_data.py (made here if they are missing).
- The config is config/config.yaml with three lines changed (data folder, conversation folder, sandbox memory),
  written to DATA/DUMMY/config.yaml. Nothing of the real conversations or tables is touched.

Each line printed is one check: PASS or FAIL, then what was seen.
"""
import asyncio, contextlib, io, os, platform, shutil, subprocess, sys, time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import yaml

ROOT  = Path(__file__).resolve().parent.parent
DUMMY = ROOT / "DATA" / "DUMMY"
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")                     # the lines and arrows printed here, also on a Windows console
LINKS = sys.platform != "win32"                              # a link made by the sandbox in a folder of a Windows drive is not counted on

# ── set up: dummy tables, a test config, an empty conversation folder ────────────────────────────────────────────
if len(list((DUMMY / "tables").glob("*.parquet"))) != 20:
    subprocess.run([sys.executable, str(ROOT / "tests" / "make_dummy_data.py")], check=True)
cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
cfg["data_dir"], cfg["conversation_dir"] = "DATA/DUMMY/tables", "DATA/DUMMY/conversations"
cfg["sandbox"]["memory"] = "1g"                              # the dummy tables are tiny; the memory test fills this fast
(DUMMY / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
os.environ["AERONET_CONFIG"] = str(DUMMY / "config.yaml")
for name in subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split():
    if name.startswith("test_"):
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)      # sandboxes left by an earlier run
shutil.rmtree(DUMMY / "conversations", ignore_errors=True)

from pydantic_ai import UsageLimits
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart, RetryPromptPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from src import config
from src.agent.build import make_agent, make_model, HARNESS_NOTE
from src.agent.run import ask
from src.conversation import manage, current, store, sandbox_state
from src.conversation.sandbox_state import start_sandbox_if_needed, state_block
from src.prompt.build import instructions
from src.terminal import view
from src.tools.sandbox_tools import run_python, view_figure
from src.tools.data_tools import list_sites, describe_columns
from src.tools.geo_tools import nearest_sites, site_coverage
from src.tools.history_tools import fetch_turn
import sandbox as sb

if "--windows-path" in sys.argv:
    sb.WINDOWS = True                                        # every sandbox call below goes the Windows way
SECRET = DUMMY / "file_of_this_machine.txt"                  # stands for any file of this machine outside the conversation folder
SECRET.write_text("TEXT-ONLY-THIS-MACHINE-HOLDS")
results = []


def section(title):
    print(f"\n── {title} " + "─" * (100 - len(title)))


def check(name, ok, seen=""):
    results.append(bool(ok))
    seen = " ".join(str(seen).split())
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"\n        seen: {seen[:300]}" if seen else ""))


def new(name):
    """A new conversation with a fresh sandbox; the sandbox of the conversation before it is stopped."""
    if current.ID:
        sb.stop(current.ID)
    manage.create(name)
    start_sandbox_if_needed()


def text_of(result):
    """A tool result as text (run_python returns a list when it shows images)."""
    return result if isinstance(result, str) else " ".join(str(item) for item in result if isinstance(item, str))


# ── the fake model ───────────────────────────────────────────────────────────────────────────────────────────────
def tool(name, cost=None, **args):
    """The model's reply 'call this tool'. cost: what this model call cost, in USD (for the cost limit test)."""
    usage = RequestUsage(input_tokens=100, output_tokens=10, cost=Decimal(str(cost))) if cost else RequestUsage()
    return ModelResponse(parts=[ToolCallPart(name, args)], usage=usage)


def final(answer):
    """The model's reply 'here is my final answer'."""
    return tool("final_result", answer=answer, kept_variables=[], summary="summary of: " + answer[:40])


def last_call_note(messages):
    """The LAST CALL note in the newest message sent to the model, or ""."""
    for part in messages[-1].parts:
        if isinstance(part, UserPromptPart) and "LAST CALL" in str(part.content):
            return str(part.content)
    return ""


def run(script, question="test question", **limits):
    """One question, answered by a fake model. script(n, messages) returns the model's reply to its n-th call.
    Returns (the stored turn, what the fake model was sent on each call, what the terminal printed)."""
    calls = []

    def model(messages, info):
        calls.append({"tools": [t.name for t in info.function_tools], "messages": messages, "note": last_call_note(messages)})
        return script(len(calls), messages)

    all_limits = {"request_limit": 50, "tool_calls_limit": 80, "total_tokens_limit": None, "cost_limit": None, **limits}
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        row = asyncio.run(ask(make_agent(FunctionModel(model)), question, limits=UsageLimits(**all_limits), show={"steps": True}))
    return row, calls, printed.getvalue()


print(f"machine: {platform.system()} {platform.machine()}; model calls made by this test: none (fake model)")

# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
section("0 · config: NASA endpoint kept, prices line commented out, nothing else changed")
real = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
on_mac = yaml.safe_load(subprocess.run(["git", "show", "origin/mac:config/config.yaml"], capture_output=True, text=True, cwd=ROOT).stdout)
differs = sorted(k for k in on_mac if on_mac[k] != real.get(k))
in_model = {k: f"{on_mac['model'][k]} -> {real['model'][k]}" for k in real["model"] if on_mac["model"][k] != real["model"][k]}
check("config.yaml against the one on `origin/mac`: the prices line is gone; apart from the model section nothing differs",
      "prices" in on_mac and "prices" not in real and set(differs) <= {"prices", "model"}, f"differs: {differs}; in the model section: {in_model or 'nothing'}")
check("model section is the NASA endpoint", real["model"]["provider"] == "openai-responses" and "nasa.gov" in real["model"]["base_url"], real["model"]["base_url"])
check("no custom prices are applied", config.PRICES == {}, config.PRICES)
model = make_model()
check("the NASA model object builds without a call", type(model).__name__ == "OpenAIResponsesModel" and model.model_name == real["model"]["model_id"], f"{type(model).__name__} {model.model_name}")

# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
section("1 · dummy tables: the host tools read all 20")
names = list(config.DATA_FILES)
found = [list_sites(dataset=d) for d in names]
check("list_sites finds the 2 sites in each of the 20 tables", all("2 site(s) match" in f and "GSFC" in f and "Kanpur" in f for f in found), found[0])
described = [describe_columns("GSFC", dataset=d) for d in names]
check("describe_columns works for a site in each of the 20 tables", all(len(d) > 200 for d in described), described[0][:200])
near = nearest_sites(39.0, -77.0)
check("nearest_sites finds GSFC next to 39 N, 77 W", "GSFC" in near, near)
coverage = site_coverage("Kanpur")
check("site_coverage spans the 20 tables", all(d in coverage for d in names), coverage[:200])

# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
section("2 · sandbox: starts on this machine, limits, tables")
new("test_sandbox")
check("the sandbox starts and answers", sb.running("test_sandbox"), f"container id {sandbox_state.sandbox_id()}")
lost = sum(1 for i in range(100) if not isinstance(sb.exec_code("test_sandbox", "1 + 1").get("result"), str))
check("100 calls in a row: no reply is lost", lost == 0, f"{lost} lost; this machine talks to the sandbox through "
      + ("docker exec with pipes (the Windows way)" if sb.WINDOWS else "docker exec (the Mac way)" if sys.platform == "darwin" else "the socket file (the Linux way)"))
flags = subprocess.run(["docker", "inspect", "test_sandbox", "--format", "{{.HostConfig.SecurityOpt}} {{.HostConfig.NetworkMode}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}}"],
                       capture_output=True, text=True).stdout.strip()
check("docker flags: no-new-privileges, no network, read-only image, no capabilities", flags == "[no-new-privileges] none true [ALL]", flags)
out = run_python("print(open('/proc/self/status').read().split('NoNewPrivs:')[1].split()[0]); import os; print(os.getuid() != 0)")
not_root = hasattr(os, "getuid")                             # Linux, Mac: your own user. Windows has no user ids: root, without any capability
check("inside the container: NoNewPrivs is 1" + (" and the user is not root" if not_root else " (the user is root on a Windows host)"), f"stdout:\n1\n{not_root}" in out, out)
out = run_python("import socket\ns = socket.socket(); s.settimeout(3)\ntry:\n    s.connect(('1.1.1.1', 53)); print('CONNECTED')\nexcept OSError as e:\n    print('no network:', e)")
check("no network inside", "no network:" in out and "CONNECTED" not in out, out)
out = run_python("open('/data/new_file.txt', 'w')")
check("/data is read-only", "ERROR" in out and "Read-only" in out, out)
out = run_python("tables = sorted(n for n in dir() if n.startswith('DATA'))\n"
                 "print(len(tables), sum(duckdb.sql(f\"SELECT count(*) FROM '{globals()[n]}'\").fetchone()[0] for n in tables))")
check("the 20 DATA_... paths open in DuckDB (20 tables, 320 rows)", "stdout:\n20 320" in out, out)
out = run_python("day = pd.read_parquet(DATA, columns=['AERONET_Site_Name', 'date', 'AOD_500nm'], filters=[('AERONET_Site_Name', '==', 'GSFC')])\n"
                 "both = duckdb.sql(f\"SELECT a.AERONET_Site_Name, count(*) AS n FROM '{DATA}' a JOIN '{DATA_INV}' i USING (AERONET_Site_Name, date) GROUP BY 1 ORDER BY 1\").df()\n"
                 "print(len(day), both.values.tolist())")
check("pandas with a site filter, and a DuckDB join of two tables on site + date", "8 [['GSFC', 8], ['Kanpur', 8]]" in out, out)
run_python("kept_number = 41")
out = run_python("kept_number + 1")
check("variables persist between calls", "result:\n42" in out, out)

section("3 · sandbox: a DuckDB query that was not run is not run behind the model's back")
out = run_python("lazy = duckdb.sql(f\"SELECT count(*) AS n FROM '{DATA}'\")\nlazy")
check("as the last expression: the result says it has not run", "result:\nDuckDBPyRelation (a query that has not run yet: add .df()" in out, out)
check("as a new variable: the variable list says the same", "'lazy': 'DuckDBPyRelation (a query that has not run yet" in out, out)
out = run_python("lazy.df()")
check("with .df() the table comes back", "DataFrame (1, 1)" in out and "16" in out, out)
check("the state block lists it the same way", "lazy: DuckDBPyRelation (a query that has not run yet" in state_block(), [l for l in state_block().splitlines() if "lazy" in l])

section("4 · sandbox: figures, and files that point out of the folder")
out = run_python("fig, ax = plt.subplots(); ax.plot([1, 2, 3]); fig.savefig('/workspace/real.png')")
check("a saved figure is shown to the model (text, label line, image)", isinstance(out, list) and len(out) == 3 and "[image: real.png," in out[1], out[:2])
out = run_python("fig, ax = plt.subplots(); ax.plot([3, 2, 1])")
check("a figure left unsaved is auto-saved as fig_001.png and shown", isinstance(out, list) and "figures saved: fig_001.png" in out[0], out[:2])
run_python("open('/workspace/notes.csv', 'w').write('a,b')")
if LINKS:
    out = run_python(f"import os\nos.symlink({str(SECRET)!r}, '/workspace/outside.png')\nos.symlink('real.png', '/workspace/inside.png')")
    check("a link saved as a figure is listed but not shown", "[image: inside.png: not a file in /workspace, not shown]" in out, [o for o in out if isinstance(o, str)])
    seen = view_figure("outside.png")
    check("view_figure refuses a link that points out of the folder", isinstance(seen, str) and "no such file" in seen, seen)
    check("view_figure refuses every link, also one that stays inside the folder (files are opened without following links)",
          "no such file" in str(view_figure("inside.png")), view_figure("inside.png"))
check("view_figure refuses a path with ..", "no such file" in str(view_figure("../../config.yaml.png")), view_figure("../../config.yaml.png"))
check("view_figure shows a real PNG", isinstance(view_figure("real.png"), list) and "[image: real.png," in view_figure("real.png")[0], view_figure("real.png")[0])
check("view_figure accepts the /workspace/ prefix", isinstance(view_figure("/workspace/real.png"), list))
check("view_figure refuses a file that is not a PNG", "only PNG files" in view_figure("notes.csv"), view_figure("notes.csv"))
check("view_figure says so when the file does not exist", "no such file" in view_figure("nothing.png"), view_figure("nothing.png"))

section("4b · guards on what the sandbox reports back")
out = run_python("open('/workspace/huge.png', 'wb').write(b'0' * 11_000_000)\nopen('/workspace/broken.png', 'w').write('not an image')")
shown = [o for o in out if isinstance(o, str)]
check("a PNG over 10 MB is listed but not sent to the model", "[image: huge.png: larger than 10 MB, not shown]" in shown, shown[1:])
check("a file that is no image is listed but not sent", "[image: broken.png: not a readable image, not shown]" in shown)
check("view_figure says the same for the 10 MB file", view_figure("huge.png") == ["[image: huge.png: larger than 10 MB, not shown]"], view_figure("huge.png"))
(current.WORKSPACE / "huge.png").unlink()
out = run_python("for i in range(3000):\n    globals()[f'many_{i}'] = i")
line = next(l for l in out.splitlines() if l.startswith("new variables"))
check("3,000 new variables: their line in the result is cut to 2,000 characters", 2000 < len(line) < 2050 and line.endswith("chars clipped]"), f"{len(line)} characters, ends: {line[-40:]}")
block = state_block().splitlines()
listed = [l for l in block if l.startswith("  ") and " — " in l]
check("3,000 variables in the kernel: the state block lists 100 and counts the rest", len(listed) == 100 and any("more variables, not listed" in l for l in block),
      next(l for l in block if "more variables" in l))
run_python("for i in range(3000):\n    del globals()[f'many_{i}']\ndel i")
asked = []
real_exec, sb.exec_code = sb.exec_code, lambda conv, code, timeout: asked.append(timeout) or {}
run_python("1", timeout=0); run_python("1", timeout=100000); run_python("1")
sb.exec_code = real_exec
check("the cell timeout is forced into 1-110 seconds (asked: 0, 100000, nothing)", asked == [1, 110, 60], asked)
out = run_python("import time; time.sleep(4)", timeout=0)
check("timeout 0 no longer switches the timer off: the cell is stopped after 1 second", "TimeoutError" in out and "[1.0" in out, out[-60:])

section("5 · sandbox: a cell that runs too long, and a call the sandbox does not answer")
out = run_python("import time; time.sleep(5)", timeout=1)
check("a cell over its timeout is stopped with an error, the sandbox stays up", "TimeoutError" in out and sb.running("test_sandbox"), out)
t0 = time.time()
out = run_python("import signal, time\nsignal.alarm(0)\ntime.sleep(14)", timeout=1)        # the cell switches its own timer off
check("a call that gets no answer: the model is told to run the cell again, not that the sandbox died",
      "did not answer this call" in out and "is not running" not in out and sb.running("test_sandbox"), f"after {time.time() - t0:.0f} s: {out}")
out = run_python("kept_number")
check("after that the sandbox still has its variables", "result:\n41" in out, out)

section("6 · sandbox: why it stopped (the host never reads or writes _killed.txt)")
if LINKS:
    run_python(f"import os; os.symlink({str(SECRET)!r}, '/workspace/_killed.txt')")           # what the old code would have read
else:
    run_python("open('/workspace/_killed.txt', 'w').write('TEXT-ONLY-THIS-MACHINE-HOLDS')")
sb.stop("test_sandbox")
r = sb.exec_code("test_sandbox", "1")
check("stopped by the user: the fixed reason, and what _killed.txt holds or points to is not read",
      sb.STOP_REASON in r["error"] and SECRET.read_text() not in r["error"], r["error"])
if LINKS:
    check("the host did not touch the _killed.txt link", os.path.islink(current.WORKSPACE / "_killed.txt"))
out = run_python("kept_number")
check("the next run_python starts a fresh sandbox: variables gone, files kept",
      "NameError" in out and (current.WORKSPACE / "real.png").exists() and sb.running("test_sandbox"), out)

config.SANDBOX["idle_minutes"] = 0.05                        # 3 seconds
new("test_idle")
config.SANDBOX["idle_minutes"] = cfg["sandbox"]["idle_minutes"]
for _ in range(20):
    if not sb.running("test_idle"):
        break
    time.sleep(1)
r = sb.exec_code("test_idle", "1")
check("idle timeout: the sandbox stops itself, the fixed reason comes back", not sb.running("test_idle") and sb.STOP_REASON in r["error"], r["error"])
check("idle timeout: no _killed.txt was written", not (current.WORKSPACE / "_killed.txt").exists(), sorted(p.name for p in current.WORKSPACE.iterdir()))

config.SANDBOX["workspace_gb"] = 0.002                       # 2 MB
new("test_storage")
config.SANDBOX["workspace_gb"] = cfg["sandbox"]["workspace_gb"]
run_python("open('/workspace/first.txt', 'w').write('kept')")
time.sleep(1.5)                                              # so the files below are clearly newer
sb.exec_code("test_storage", "for i in range(3):\n    open(f'/workspace/big{i}.bin', 'wb').write(b'0' * 1_000_000)")
for _ in range(20):
    if not sb.running("test_storage"):
        break
    time.sleep(1)
left = sorted(p.name for p in current.WORKSPACE.iterdir())
r = sb.exec_code("test_storage", "1")
check("storage cap: the sandbox is stopped, the fixed reason comes back", not sb.running("test_storage") and sb.STOP_REASON in r["error"], r["error"])
check("storage cap: the newest files were deleted, the oldest kept, no _killed.txt written",
      "first.txt" in left and "_killed.txt" not in left and len([n for n in left if n.startswith("big")]) < 3, left)

new("test_memory")
r = sb.exec_code("test_memory", "import numpy as np\nfill = np.ones(400_000_000)")          # 3.2 GB in a 1 GB sandbox
check("memory limit: the sandbox is killed, and the call that killed it already gets the fixed reason", not sb.running("test_memory") and sb.STOP_REASON in r["error"], r["error"])
check("memory limit: no _killed.txt was written", not (current.WORKSPACE / "_killed.txt").exists())

# ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════
section("7 · time now, in the block on top of every question")
new("test_agent")
row, calls, printed = run(lambda n, messages: final("plain answer"))
prompt = str(calls[0]["messages"][-1].parts[-1].content)
lines = prompt.splitlines()
check("the question the model gets starts with the state block and its time line", lines[0] == "### sandbox state now" and lines[1].startswith("time now: "), lines[:2])
stamp = datetime.strptime(lines[1][10:26], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
check("the time is the clock of this machine in UTC, with the right weekday",
      abs((datetime.now(timezone.utc) - stamp).total_seconds()) < 120 and lines[1].endswith(f"UTC ({stamp:%A})"), lines[1])
system = instructions()
check("the system prompt explains the line but holds no time itself (it stays the same text, so it is cached)",
      '"sandbox state now" block: the time now' in system and "time now: 20" not in system)
check("a question with no limit near: stored as ok, no last-call note, all 8 tools offered",
      row["status"] == "ok" and not calls[0]["note"] and len(calls[0]["tools"]) == 8, f"status {row['status']}, tools {calls[0]['tools']}")

row, calls, printed = run(lambda n, messages: tool("final_result", answer="short answer", kept_variables=[], summary="long " * 200))
check("a 1,000-character summary from the model is stored cut to 300 characters", len(row["model_summary"]) == 300 and row["status"] == "ok", f"{len(row['model_summary'])} characters stored")

section("8 · last call: the model is told, the tools are taken away, the turn is stored as forced")
row, calls, printed = run(lambda n, messages: tool("run_python", code=f"step = {n}") if n < 3 else final("answer at the request limit"), request_limit=3)
check("request limit 3: calls 1 and 2 have no note and all tools", not calls[0]["note"] and not calls[1]["note"] and len(calls[1]["tools"]) == 8)
check("request limit 3: call 3 gets the note naming the limit", "this is model call 3 of the 3 allowed" in calls[2]["note"], calls[2]["note"][:160])
check("request limit 3: the note also tells the model to think briefly and keep the answer compact", "think briefly, plan and re-check nothing, and keep the answer compact" in calls[2]["note"])
check("request limit 3: call 3 is offered no tools (only the final answer is left)", calls[2]["tools"] == [], calls[2]["tools"])
check("request limit 3: stored as forced, with the answer, 3 model calls", row["status"] == "forced" and row["answer"] == "answer at the request limit" and row["requests"] == 3,
      f"status {row['status']}, requests {row['requests']}")
check("request limit 3: the terminal prints it", "last call -> this is model call 3 of the 3 allowed" in printed and "=== FORCED final answer" in printed, printed.strip().splitlines()[-2:])

row, calls, printed = run(lambda n, messages: tool("run_python", code=f"step = {n}") if n < 3 else final("answer at the tool limit"), tool_calls_limit=2)
check("tool-call limit 2: after 2 tool calls the next call gets the note naming that limit", "all 2 tool calls allowed for this question are used" in calls[2]["note"] and not calls[1]["note"], calls[2]["note"][:160])
check("tool-call limit 2: no tools on that call, stored as forced", calls[2]["tools"] == [] and row["status"] == "forced", f"status {row['status']}")

row, calls, printed = run(lambda n, messages: tool("run_python", cost=0.48, code=f"step = {n}") if n < 3 else final("answer at the cost limit"), cost_limit=1.0)
check("cost limit $1: after $0.96 (95 %) the next call gets the note naming the money", "$0.9600 of the $1.0 allowed" in calls[2]["note"] and not calls[1]["note"], calls[2]["note"][:160])
check("cost limit $1: no tools on that call, stored as forced", calls[2]["tools"] == [] and row["status"] == "forced", f"status {row['status']}, cost {row['cost_usd']}")

row, calls, printed = run(lambda n, messages: tool("run_python", code="again = 1"), request_limit=2)      # a model that ignores the note
check("a model that ignores the note and asks for a tool anyway: stopped by the limit, no answer stored",
      row["status"] == "stopped" and row["answer"] is None and len(calls) == 2, f"status {row['status']}, calls {len(calls)}; {printed.strip().splitlines()[-2][:120]}")
stopped_turn = row["turn"]

section("9 · an answer that names a file that does not exist")
def creates_then_answers(n, messages):
    if n == 1: return final("see /workspace/made_later.csv")
    if n == 2: return tool("run_python", code="open('/workspace/made_later.csv', 'w').write('a,b')")
    return final("see /workspace/made_later.csv")
row, calls, printed = run(creates_then_answers)
retry = [str(p.content) for p in calls[1]["messages"][-1].parts if isinstance(p, RetryPromptPart)]
check("a retry is left: the answer goes back to the model with the new instruction", retry and "do not exist in /workspace: made_later.csv" in retry[0] and "Either create them now with run_python" in retry[0], retry)
check("the model then writes the file: stored as ok, no note added", row["status"] == "ok" and HARNESS_NOTE not in row["answer"], f"status {row['status']}: {row['answer']}")

row, calls, printed = run(lambda n, messages: final("see /workspace/never.png") if n == 1 else final("the file never.png could not be made"))
check("the model rewrites the answer without the path: stored as ok", row["status"] == "ok" and row["answer"] == "the file never.png could not be made", f"status {row['status']}: {row['answer']}")

row, calls, printed = run(lambda n, messages: final("see /workspace/never.png and /workspace/also_never.csv"))
check(f"the model insists until the {config.RETRIES} retries are used up: the answer is kept, with a note naming the files",
      len(calls) == config.RETRIES + 1 and row["answer"].endswith(f"{HARNESS_NOTE} these files named above do NOT exist in /workspace: also_never.csv, never.png. "
                                                                   "The retry budget was used up before they were written."), f"{len(calls)} calls: {row['answer']}")
check("... and the turn is stored as forced", row["status"] == "forced", f"status {row['status']}")

row, calls, printed = run(lambda n, messages: tool("run_python", code="x = 1") if n == 1 else final("see /workspace/never.png"), request_limit=2)
check("on the last call (no retry possible): the answer is kept, the note says a usage limit ended the question",
      row["status"] == "forced" and "never.png. The question ended at a usage limit before they were written." in row["answer"], row["answer"])

row, calls, printed = run(lambda n, messages: tool("run_python", code="open('/workspace/there.csv', 'w').write('a,b')") if n == 1 else final("see /workspace/there.csv"))
check("a file that exists: no retry, no note, stored as ok", row["status"] == "ok" and len(calls) == 2 and HARNESS_NOTE not in row["answer"], f"status {row['status']}: {row['answer']}")

section("10 · a rejected tool call is cut in the later prompts")
def longest(messages, kind):
    """The longest rejected-call text (kind 'call') or validation message (kind 'retry') in what the model is sent."""
    sizes = [len(p.args_as_json_str()) if kind == "call" else len(p.model_response()) for m in messages for p in m.parts
             if (kind == "call" and isinstance(p, ToolCallPart) and p.tool_name == "run_python") or (kind == "retry" and isinstance(p, RetryPromptPart))]
    return max(sizes, default=0)

junk = "x = 1  # " + "junk " * 4000                          # 20,000 characters
row, calls, printed = run(lambda n, messages: tool("run_python", cod=junk) if n == 1 else final("done"))         # 'cod': a wrong argument name
check("a 20,000-character rejected call comes back cut to 2,000 characters (+ a line saying how much was cut)",
      2000 < longest(calls[1]["messages"], "call") < 2100, f"rejected call as sent again: {longest(calls[1]['messages'], 'call')} characters")
check("its validation message, which repeats the whole call, is cut the same way", 2000 < longest(calls[1]["messages"], "retry") < 2100,
      f"validation message: {longest(calls[1]['messages'], 'retry')} characters")
check("the cut text says how much is missing", "characters cut]" in str(calls[1]["messages"][-1].parts[0].content)[-40:], str(calls[1]["messages"][-1].parts[0].content)[-40:])

long_code = "y = 2  # " + "fine " * 1000                     # 5,000 characters, a valid call
row, calls, printed = run(lambda n, messages: tool("run_python", code=long_code) if n == 1 else final("done"))
check("a long call that was ACCEPTED is left whole", longest(calls[1]["messages"], "call") > 5000, f"{longest(calls[1]['messages'], 'call')} characters")
row, calls, printed = run(lambda n, messages: tool("run_python", cod="z = 3") if n == 1 else final("done"))
check("a short rejected call is left as it is", "characters cut" not in str(calls[1]["messages"]) and row["status"] == "ok")

section("11 · a restarted sandbox: the model is told why, with the fixed reason")
sb.stop("test_agent")
row, calls, printed = run(lambda n, messages: final("answer after a restart"))
prompt = str(calls[0]["messages"][-1].parts[-1].content)
check("the state block says the kernel restarted and gives the fixed reason", f"kernel: restarted ({sb.STOP_REASON})" in prompt, [l for l in prompt.splitlines() if l.startswith("kernel")])

section("12 · earlier turns: the index, fetch_turn, and forced turns in the history")
run(lambda n, messages: tool("run_python", code="x = 1") if n == 1 else final("see /workspace/never.png"), request_limit=2)     # one more forced turn, a recent one
turns = {t["turn"]: t["status"] for t in store.all_turns()}
forced_turn = min(n for n, s in turns.items() if s == "forced")
shown = [t["turn"] for t in store.recent_turns()]
older = [t["turn"] for t in store.older_turns()]
check(f"{len(turns)} turns stored; the model sees the last {config.KEEP_TURNS} finished ones in full, forced ones included, the stopped one never",
      len(shown) == config.KEEP_TURNS and stopped_turn not in shown + older and forced_turn in older and any(turns[n] == "forced" for n in shown), f"in full: {shown}, as index lines: {older}")
def asks_for_old_turns(n, messages):
    return tool("fetch_turn", turns=[forced_turn, shown[-1], stopped_turn]) if n == 1 else final("done")
row, calls, printed = run(asks_for_old_turns)
parts = [str(p.content) for m in calls[0]["messages"] for p in m.parts if hasattr(p, "content")]      # everything the model was sent
index = next((p for p in parts if p.startswith("Earlier turns")), "")
check("the index of earlier turns starts with the instruction to call fetch_turn first",
      index.startswith("Earlier turns, one line each. When the question refers to one of them") and "call fetch_turn with the turn number(s) first" in index, index[:230])
check("it has one line per older finished turn and none for the stopped one",
      all(f"\nturn {n}: " in index for n in older) and f"\nturn {stopped_turn}: " not in index, index.splitlines()[1:4])
fetched = next(str(p.content) for p in calls[1]["messages"][-1].parts if isinstance(p, ToolReturnPart))
check("fetch_turn gives the full question and answer of an old forced turn", f"### turn {forced_turn}" in fetched and "answer at the request limit" in fetched, fetched[:200])
check("fetch_turn does not repeat a turn that is already in full, and knows no stopped turn",
      "already in your context in full" in fetched and f"turn {stopped_turn}: no such turn" in fetched, fetched[-120:])
check("a recent forced answer is in the history in full, harness note included", any(HARNESS_NOTE in p and "[this turn did]" in p for p in parts))

new("test_short")
row, calls, printed = run(lambda n, messages: final("first"))
row, calls, printed = run(lambda n, messages: final("second"))
parts = [str(p.content) for m in calls[0]["messages"] for p in m.parts if hasattr(p, "content")]
check(f"with fewer than {config.KEEP_TURNS + 1} turns there is no index of earlier turns", not any(p.startswith("Earlier turns") for p in parts) and any("first" in p for p in parts),
      f"{len(parts)} parts sent: the marker, question 1, answer 1, question 2")

section("13 · the terminal")
manage.load("test_agent")
def shown_as(turn):
    with view.console.capture() as captured:
        view.show_turn(store.all_turns()[turn - 1], {})
    return captured.get()
check("a forced turn is shown with its answer and a warning line", "forced: a usage limit or the retry budget ended the question" in shown_as(forced_turn) and "answer at the request limit" in shown_as(forced_turn))
check("a stopped turn is shown as stopped, without an answer", "stopped by a usage limit: no answer stored" in shown_as(stopped_turn))
check("a normal turn has neither line", "forced" not in shown_as(1) and "stopped" not in shown_as(1) and "plain answer" in shown_as(1))
sb.stop(current.ID)
started = subprocess.run([sys.executable, "-m", "src.terminal"], input="/new test_terminal\n/state\n/stop\n/list\n/quit\n", capture_output=True, text=True, encoding="utf-8",
                         cwd=ROOT, timeout=300, env={**os.environ, "PYTHONUTF8": "1"})
check("python -m src.terminal starts with the NASA model, makes a conversation, shows the state block with the time, stops",
      started.returncode == 0 and "AERONET agent" in started.stdout and f"{config.MODEL_ID} (openai-responses)" in started.stdout and "time now: 20" in started.stdout
      and "sandbox test_terminal stopped" in started.stdout, started.stdout[-300:] + started.stderr[-300:])

# ── clean up ─────────────────────────────────────────────────────────────────────────────────────────────────────
for name in subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split():
    if name.startswith("test_"):
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
print(f"\n{sum(results)} of {len(results)} checks passed" + ("" if all(results) else f"; {len(results) - sum(results)} FAILED"))
sys.exit(0 if all(results) else 1)
