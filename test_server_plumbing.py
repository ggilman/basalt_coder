# E2E test of the server plumbing with Basalt's mock engine (no model file
# needed): config write -> docker run -> /health -> /v1/models -> chat -> stop.
import json
import os
import sys
import time

_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (_SELF_DIR, os.path.join(_SELF_DIR, "localcode_lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from localcode_lib import brand
brand.configure(brand.BRAND_BASALT)
from localcode_lib import paths
paths.PROJECT_SCRIPTS_DIR = _SELF_DIR
paths.SCRIPT_PATH = os.path.join(_SELF_DIR, "basalt-coder.py")
paths.MENU_PATH = os.path.join(_SELF_DIR, "setup.py")
paths.STATUS_PATH = os.path.join(_SELF_DIR, "status.py")

import bc_data
from bc_engine import BasaltAdapter
from localcode_lib import context, server as server_mod, util

adapter = BasaltAdapter()
context.configure(adapter)

# a setup.json the adapter's current_data_dir() can read
os.makedirs(paths.APP_DIR, exist_ok=True)
setup_path = paths.SETUP_PATH
if not os.path.isfile(setup_path):
    util.write_text_file(setup_path, json.dumps({
        "family": "qwen4", "model": "NVFP4", "context": 0, "kv": "fp16",
        "dataDir": os.path.join(os.path.expanduser("~"), "ai-models", "models"),
        "port": 8082, "isolation": "none", "engineIsolation": "none",
        "startOpencode": False,
    }, indent=2))

variant = bc_data.VARIANTS[1]  # Qwen4 NVFP4
print("variant:", variant["title"])

install = adapter.discover_install()
assert install, "no basalt image found"
print("install:", install["image"])

# mock-engine config through the same code path
config_path = os.path.join(paths.APP_DIR, "run", "basalt_config.json")
os.makedirs(os.path.dirname(config_path), exist_ok=True)
util.write_text_file(config_path, json.dumps({
    "version": 2,
    "models": [{"model": "mock"}],
    "server": {"port": 8080, "mock-engine": True,
               "script": "The server answered."},
}, indent=2))
print("config written:", config_path)

port = 8099
argv = adapter.launch_command(install, config_path, port, [], None)
print("argv:", " ".join(argv))

import subprocess
proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

ok = server_mod.wait_server_ready(proc, port)
print("ready:", ok)
if ok:
    health = server_mod.engine_health(port)
    print("health:", json.dumps(health))
    models = server_mod.engine_models(port)
    print("models:", [m.get("id") for m in models])
    good, err, body = server_mod.engine_chat_completion(port, models[0]["id"] if models else "mock")
    print("chat:", good, err, (body or {}).get("choices", [{}])[0].get("message", {}).get("content"))

print("stopping...")
stopped = adapter.stop_servers()
print("stopped:", stopped)
time.sleep(2)
print("processes:", server_mod.server_processes())
