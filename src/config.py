"""Reads config/config.yaml once. Every other module takes its settings from here, under the names notebook 09 used.

Another config file: AERONET_CONFIG=/path/to/other.yaml python -m src.terminal
"""
import os
from pathlib import Path

import yaml
import sandbox as sb

from . import PROJECT_ROOT

CONFIG_FILE = Path(os.environ.get("AERONET_CONFIG", PROJECT_ROOT / "config" / "config.yaml"))
_cfg = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))

# folders (a relative path starts at the project folder; an absolute one is taken as is)
CONV_DIR = PROJECT_ROOT / _cfg["conversation_dir"]     # one sub-folder per conversation = the sandbox's /workspace
DATA_DIR   = PROJECT_ROOT / _cfg["data_dir"]                                   # mounted read-only at /data in the sandbox
DATA_FILES = {name: DATA_DIR / f for name, f in _cfg["data_files"].items()}   # dataset name -> parquet, for list_sites / describe_columns
PARQUET    = DATA_FILES["aod_l2"]                                              # the main table: solar AOD Level 2.0 daily means
DB_FILE  = CONV_DIR / _cfg["db_file"]
sb.CONV_DIR, sb.DATA_DIR = CONV_DIR, DATA_DIR          # the sandbox client has its own defaults; the config wins

# the conversation
KEEP_TURNS          = _cfg["keep_turns"]
CONV_COST_LIMIT     = _cfg["conv_cost_limit"]
MAX_IMAGES_PER_CALL = _cfg["max_images_per_call"]
MAX_SITE_ROWS       = _cfg["max_site_rows"]
GEOCODER            = _cfg["geocoder"]                 # url, user_agent, max_places_per_call (geocode tool)

# the model
PROVIDER         = _cfg["model"]["provider"]          # bedrock-mantle | openai-compatible
REGION           = _cfg["model"]["region"]
BASE_URL         = _cfg["model"]["base_url"].format(region=REGION)
API_KEY          = os.path.expandvars(str(_cfg["model"]["api_key"]))   # ${OPENAI_API_KEY} -> the environment variable
MODEL_ID         = _cfg["model"]["model_id"]
REASONING_EFFORT = _cfg["model"]["reasoning_effort"]
MAX_TOKENS       = _cfg["model"]["max_tokens"]
PROMPT_CACHE_KEY = _cfg["model"]["prompt_cache_key"]
UPDATE_PRICES    = _cfg["model"].get("update_prices", True)   # download the latest price table at startup + hourly
PRICES           = _cfg["model"].get("prices") or {}  # {input, cache_read, cache_write, output}: USD per M tokens, None = built-in

# one question
LIMITS       = _cfg["limits"]            # request_limit, tool_calls_limit, total_tokens_limit, cost_limit
TOOL_TIMEOUT = _cfg["tool_timeout"]
RETRIES      = _cfg["retries"]

# the sandbox
SANDBOX                = _cfg["sandbox"]  # memory, cpus, workspace_gb, idle_minutes -> sb.start()
MAX_RUNNING_CONTAINERS = _cfg["max_running_containers"]

# the terminal
VERBOSE = _cfg["terminal"]["verbose"]     # {steps, step_tokens, tool_calls, summary, kept_variables, files, turn_tokens, conversation_cost}
