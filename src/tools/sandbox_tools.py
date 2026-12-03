"""Section 4 · The tools that touch the sandbox: run_python and view_figure. (kernel_state and reset_kernel of
notebook 09 were dropped on 2026-10-08: the state block and run_python's variable diff already tell the model
what the kernel holds, and a reset frees no memory.)

run_python returns a list when the cell saved PNGs: the usual text, then for each PNG one line
`[image: name, WxH px, ≈N tokens]` followed by the image itself. At most MAX_IMAGES_PER_CALL images per cell;
the others are named so the model can view_figure one. view_figure(name) returns one PNG from /workspace the
same way. image_for_model(name) builds the label line + image pair for both; the token estimate is a pixel fit
measured on GPT-5.6 Luna on 2026-09-30 (≈ 190 + 0.94 per 1000 px).
"""
import io
import os
import re
import stat

from PIL import Image as PILImage
from pydantic_ai.messages import BinaryImage
import sandbox as sb

from .. import config
from ..conversation import current
from ..conversation.sandbox_state import start_sandbox_if_needed


FILE_NAME = re.compile(r"[\w.\-]+")       # a plain file name: no folder in it
MAX_LINE = 2000                           # characters of one list line of a run_python result (variables, files): the
                                          # sandbox makes these lists, and code can create a million variables or files
MAX_IMAGE_MB = 10                         # a larger PNG is not sent to the model


def clip_line(text):
    """One line of a tool result, cut to MAX_LINE characters."""
    return text if len(text) <= MAX_LINE else f"{text[:MAX_LINE]} ... [{len(text) - MAX_LINE} chars clipped]"


def open_in_folder(folder, name):
    """Open, for reading, a file the sandbox named: an open file, or None when the name is not a plain file
    directly inside this conversation folder. The container writes its /workspace, so nothing in it is trusted:
    - the name may hold no path (no "/", no "..");
    - the file is opened WITHOUT following a link (O_NOFOLLOW) and the caller reads from what was opened, so
      swapping the file for a link to another file of this machine, between a check and the read, gains nothing;
    - only a regular file passes (O_NONBLOCK: a named pipe must not hang the open).
    Windows has neither flag: there a link is refused by the check alone, and O_BINARY keeps the bytes as they are."""
    if not FILE_NAME.fullmatch(name) or name in (".", "..") or (folder / name).is_symlink():
        return None
    try:
        fd = os.open(folder / name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    return os.fdopen(fd, "rb")


def image_for_model(name):
    """One PNG from /workspace as the model receives it: a label line, then the image itself; when the name is
    not a readable PNG of this conversation, one line saying so."""
    file = open_in_folder(current.WORKSPACE, name)
    if file is None:
        return [f"[image: {name}: not a file in /workspace, not shown]"]
    with file:
        if os.fstat(file.fileno()).st_size > MAX_IMAGE_MB * 1e6:
            return [f"[image: {name}: larger than {MAX_IMAGE_MB} MB, not shown]"]
        data = file.read()
    try:
        width, height = PILImage.open(io.BytesIO(data)).size
    except Exception:
        return [f"[image: {name}: not a readable image, not shown]"]
    tokens = int(190 + 0.94 * width * height / 1000)      # fitted on Luna 2026-09-30; the API does not report image tokens
    label = f"[image: {name}, {width}x{height} px, ≈{tokens} tokens]"
    return [label, BinaryImage(data=data, media_type="image/png")]


def run_python(code: str, timeout: int = 60) -> str | list:
    '''Run Python code in this conversation's sandbox (a persistent IPython kernel) and return what happened.
    Pre-imported: numpy as np, pandas as pd, matplotlib.pyplot as plt, seaborn as sns.
    Also imported: duckdb, with a 2 GB limit of its own (a query that needs more fails with an error instead of
    killing the kernel). 20 read-only parquet tables under /data, their paths pre-set as DATA, DATA_L15, DATA_MONTHLY,
    DATA_L15_MONTHLY, DATA_POINTS, DATA_L15_POINTS, DATA_LUNAR, DATA_LUNAR_L15, DATA_INV, DATA_INV_L15_DAILY,
    DATA_INV_MONTHLY, DATA_INV_L15_MONTHLY, DATA_INV_POINTS, DATA_INV_L15_POINTS, DATA_ALM_DAILY,
    DATA_ALM_L15_DAILY, DATA_ALM_MONTHLY, DATA_ALM_L15_MONTHLY, DATA_ALM, DATA_ALM_L15; the data dictionary says
    what each holds. Together they are far larger than the memory of the sandbox (DATA_POINTS and DATA_L15_POINTS
    are about 10 GB each): never read a whole table. Read one site with a column list
    (pd.read_parquet(path, columns=[...], filters=[("AERONET_Site_Name", "==", site)])), and do anything over many
    sites as an aggregation inside DuckDB that returns only the small result
    (duckdb.sql(f"SELECT ... FROM '{DATA_LUNAR}' WHERE ... GROUP BY ...").df()); the large_tables skill has the rules.
    Variables persist between calls.
    Limits: no network and no files outside /data (read-only) and /workspace; memory, CPU and storage caps as in
    the sandbox environment block of the system prompt, and a cell that exceeds them or the timeout (default 60 s)
    is killed, the variables of a killed kernel are gone (files stay); a failed cell leaves nothing behind and is
    re-run from scratch; nothing is shown beyond 4000 characters per field and 4 images per call; a DuckDB
    relation that is not run (.df()) comes back as "a query that has not run yet", not as a table.
    What comes back, like a notebook cell:
    - stdout: everything you print(); stderr: warnings.
    - result: the value of the last expression if it is not an assignment (a DataFrame comes back as shape, dtypes,
      head and tail). Assign to a variable to suppress it.
    - stdout, stderr and result are each cut to 4000 characters (middle removed, marked "[N chars clipped]").
      Show only what you need: a small slice, .to_string() on a few rows, or aggregate first. Never print a whole
      table; save it as CSV under /workspace/ and report the file name.
    - Figures: save them yourself with fig.savefig('/workspace/<descriptive_name>.png'); any figure left open is
      auto-saved as fig_NNN.png. No plt.show(). All PNG names written by the cell are returned under figures,
      and the images themselves are shown to you right after (the first 4 per call): look at them for double checking or verification.
    - new/changed variables with type and shape, files written, elapsed time and memory.
    Write any export (parquet, csv, png) under /workspace/.

    Args:
        code: the Python code of one cell, as in a notebook: one step (load, aggregate, test, check or plot), at
            most about 20 lines, ending with the object to show or a print of it.
        timeout: seconds the cell may run before it is killed (default 60, at most 110: the tool call itself is cut
            off at 120 s, so a longer step is split into cells, never given a bigger timeout).
    '''
    timeout = max(1, min(int(timeout), 110))      # whatever the model asks for: 0 would switch the cell's timer off
    start_sandbox_if_needed()
    r = sb.exec_code(current.ID, code, timeout)
    out = []
    if r.get("stdout"):       out.append("stdout:\n" + r["stdout"].rstrip())
    if r.get("stderr"):       out.append("stderr:\n" + r["stderr"].rstrip())
    if r.get("error"):        out.append("ERROR: " + r["error"])
    if r.get("result"):       out.append("result:\n" + r["result"])
    if r.get("figures"):      out.append(clip_line("figures saved: " + ", ".join(r["figures"])))
    if r.get("new_files"):    out.append(clip_line("files written: " + ", ".join(r["new_files"])))
    if r.get("vars_new"):     out.append(clip_line(f"new variables: {r['vars_new']}"))
    if r.get("vars_changed"): out.append(clip_line(f"changed variables: {r['vars_changed']}"))
    if "elapsed_s" in r:      out.append(f"[{r['elapsed_s']} s | memory used {r['rss_mb']} of {r.get('memory_limit_mb')} MB]")
    text = "\n".join(out) or "(no output)"

    figures = r.get("figures") or []
    if not figures:
        return text

    # the text, then the images the cell saved (at most MAX_IMAGES_PER_CALL): the model sees them in this result
    content = [text]
    for name in figures[:config.MAX_IMAGES_PER_CALL]:
        content += image_for_model(name)
    not_shown = figures[config.MAX_IMAGES_PER_CALL:]
    if not_shown:
        content.append(clip_line(f"[{len(not_shown)} more figures saved but not shown: {', '.join(not_shown)}; view_figure(name) shows one]"))
    return content


def view_figure(name: str) -> str | list:
    '''Look at one PNG from /workspace, e.g. a figure made in an earlier question (earlier answers name their files).
    Do NOT use it for figures made in this question: every run_python result already shows you the PNGs it saved,
    and once you have seen an image it stays in front of you. Use it only when the question depends on what an
    older figure shows and the earlier answer does not already say it. Each image costs a few hundred tokens.
    Limits: PNG files directly in this conversation's /workspace only (no CSV, no sub-folder, no link, no other
    conversation), at most 10 MB; a file the storage guard deleted is gone; it shows the image, it does not read
    numbers off it for you.

    Args:
        name: the PNG's file name in /workspace as an earlier answer gave it ("gsfc_annual_aod500.png"; a
            "/workspace/" or "sandbox:" prefix is accepted).
    '''
    name = name.replace("sandbox:", "").replace("/workspace/", "")    # accept the full path too
    if not name.lower().endswith(".png"):
        return f"{name}: only PNG files can be viewed"
    content = image_for_model(name)
    if "not a file in /workspace" in content[0]:
        return f"{name}: no such file in /workspace (check the name in the earlier answer). The file could also have been deleted! or maybe check the spelling of the name."
    return content
