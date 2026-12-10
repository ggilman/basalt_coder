# Focused check of the readiness gate: OpenCode must not start while Basalt is
# still loading the weights. Basalt lists every configured model in /v1/models
# whether loaded or not, so the old "models listed => ready" fallback declared
# the server ready mid-load. The adapter's health_ready verdict on /health's
# loaded flag is what wait_server_ready now waits on.
import os
import sys

_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (_SELF_DIR, os.path.join(_SELF_DIR, "localcode_lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from localcode_lib import brand
brand.configure(brand.BRAND_BASALT)
from localcode_lib import paths
paths.PROJECT_SCRIPTS_DIR = _SELF_DIR

import bc_engine
from bc_engine import BasaltAdapter
from localcode_lib import context, server as server_mod

adapter = BasaltAdapter()
context.configure(adapter)

failures = []


def check(name, got, want):
    ok = got == want
    print("%-58s %s (got %r, want %r)" % (name, "PASS" if ok else "FAIL", got, want))
    if not ok:
        failures.append(name)


# --- the adapter's verdict on /health payloads -------------------------------
basalt_loading = {"service": "basalt", "status": "ok", "loaded": False,
                  "loading": True, "percent": 37.0, "model": "qwen4"}
basalt_loaded = {"service": "basalt", "status": "ok", "loaded": True,
                 "loading": False, "percent": None, "model": "qwen4"}
basalt_booting = {"service": "basalt", "status": "starting", "loaded": False,
                  "loading": False}

check("health_ready: loading weights -> not ready",
      adapter.health_ready(basalt_loading), False)
check("health_ready: weights loaded -> ready",
      adapter.health_ready(basalt_loaded), True)
check("health_ready: booting, nothing loaded -> not ready",
      adapter.health_ready(basalt_booting), False)

# --- engine_ready honours the verdict, ignoring the model listing ------------
# Basalt answers /v1/models with the configured model even while loading; the
# old heuristic would return True here. The verdict must win.
_orig_health = server_mod.engine_health
_orig_models = server_mod.engine_models
try:
    server_mod.engine_health = lambda port: dict(basalt_loading)
    server_mod.engine_models = lambda port: [{"id": "qwen4-nvfp4"}]
    check("engine_ready: /health loading + model listed -> NOT ready",
          server_mod.engine_ready(8082), False)

    server_mod.engine_health = lambda port: dict(basalt_loaded)
    server_mod.engine_models = lambda port: [{"id": "qwen4-nvfp4"}]
    check("engine_ready: /health loaded -> ready",
          server_mod.engine_ready(8082), True)

    # no health payload at all (server not answering yet) -> not ready
    server_mod.engine_health = lambda port: None
    check("engine_ready: no /health -> not ready",
          server_mod.engine_ready(8082), False)

    # --- engines without a health_ready verdict keep the generic heuristic ---
    class GenericAdapter(BasaltAdapter):
        def health_ready(self, health):
            return None  # no opinion: fall back to loaded-or-listed

    context.configure(GenericAdapter())
    server_mod.engine_health = lambda port: {"service": "basalt", "loaded": True}
    server_mod.engine_models = lambda port: []
    check("generic adapter: loaded flag alone -> ready",
          server_mod.engine_ready(8082), True)
    server_mod.engine_health = lambda port: {"service": "basalt", "loaded": False}
    server_mod.engine_models = lambda port: [{"id": "m"}]
    check("generic adapter: model listed -> ready (heuristic intact)",
          server_mod.engine_ready(8082), True)
    server_mod.engine_models = lambda port: []
    check("generic adapter: nothing loaded, nothing listed -> not ready",
          server_mod.engine_ready(8082), False)
finally:
    server_mod.engine_health = _orig_health
    server_mod.engine_models = _orig_models
    context.configure(adapter)

# --- load percent for the heartbeat ------------------------------------------
server_mod.engine_health = lambda port: {"service": "basalt", "loaded": False,
                                         "loading": True, "percent": 42.5}
check("engine_load_percent: reports the engine's percent",
      server_mod.engine_load_percent(8082), 42.5)
server_mod.engine_health = lambda port: {"service": "basalt", "loaded": True,
                                         "percent": None}
check("engine_load_percent: None when the engine has no percent",
      server_mod.engine_load_percent(8082), None)
server_mod.engine_health = lambda port: None
check("engine_load_percent: None when the server does not answer",
      server_mod.engine_load_percent(8082), None)

print()
if failures:
    print("FAILED: %d check(s): %s" % (len(failures), ", ".join(failures)))
    sys.exit(1)
print("all readiness-gate checks passed")
