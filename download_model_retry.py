# Resilient model download driver: retries the tool's own download_model
# (which resumes via curl -C -) until the pack is complete.
import os
import sys
import time

_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (_SELF_DIR, os.path.join(_SELF_DIR, "localcode_lib")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from localcode_lib import brand
brand.configure(brand.BRAND_BASALT)
from localcode_lib import paths, console, util
import bc_data
from bc_engine import BasaltAdapter

adapter = BasaltAdapter()
variant = next(v for v in bc_data.VARIANTS
               if v["family"] == "qwen4" and v["model"] == "NVFP4")
data_dir = os.path.join(os.path.expanduser("~"), "ai-models", "models")

expected = int(variant["file_size"])
for attempt in range(1, 25):
    if os.path.isfile(adapter.model_path(variant, data_dir)):
        try:
            if os.path.getsize(adapter.model_path(variant, data_dir)) == expected:
                print("COMPLETE", flush=True)
                sys.exit(0)
        except OSError:
            pass
    print("=== attempt %d ===" % attempt, flush=True)
    try:
        adapter.download_model(variant, data_dir, console, util)
        if os.path.getsize(adapter.model_path(variant, data_dir)) == expected:
            print("COMPLETE", flush=True)
            sys.exit(0)
    except Exception as exc:
        print("attempt failed: %s" % exc, flush=True)
    part = adapter.model_path(variant, data_dir) + ".part"
    if os.path.isfile(part):
        print("progress: %.1f / %.1f GB" % (os.path.getsize(part) / 2**30, expected / 2**30),
              flush=True)
    time.sleep(10)

print("GAVE UP", flush=True)
sys.exit(1)
