#!/usr/bin/env python3
"""basalt-coder - OpenCode launch and setup utility for the Basalt engine.

Runs on Windows and Linux. Installs per-user. The Basalt server runs in a
container (Basalt's own engine + Python server on the CUDA 13 runtime), so no
host CUDA toolkit or Python environment is needed - only Docker.

Modes:
    basalt-coder.py [-CheckOnly] [-Family flash-next|qwen4|qwen38-27b|deepseek41]
        [-Model NAME] [-Context N] [-Kv QUANT] [-DataDir PATH] [-Port N] [-NoLaunch]
        [-Update] [-Stop] [-Status] [-Setup] [-Isolation none|local|docker|podman|wsl]
        [-EngineIsolation none|docker|podman|wsl] [-Alias] [-NoAlias] [-NoGui]
        [-AliasShell auto|cmd|powershell|bash|zsh] [-StartOpencode|-NoOpencode]
        [-RotateApiKey] [-Help]
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import time

# ----------------------------------------------------------------------------------------------------
# bootstrap: brand first, then paths, then the adapter, then everything else
# ----------------------------------------------------------------------------------------------------

_SELF_DIR = os.path.dirname(os.path.abspath(__file__))
_LIB_DIR = os.path.join(_SELF_DIR, "localcode_lib")
for _p in (_SELF_DIR, _LIB_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from localcode_lib import brand  # noqa: E402

brand.configure(brand.BRAND_BASALT)

from localcode_lib import paths  # noqa: E402

paths.PROJECT_SCRIPTS_DIR = _SELF_DIR
paths.SCRIPT_PATH = os.path.join(_SELF_DIR, "basalt-coder.py")
paths.MENU_PATH = os.path.join(_SELF_DIR, "setup.py")
paths.STATUS_PATH = os.path.join(_SELF_DIR, "status.py")

import bc_data  # noqa: E402
from bc_engine import BasaltAdapter  # noqa: E402

from localcode_lib import context  # noqa: E402

ADAPTER = BasaltAdapter()
context.configure(ADAPTER)

from localcode_lib import cli  # noqa: E402
from localcode_lib import console  # noqa: E402
from localcode_lib import constants  # noqa: E402
from localcode_lib import server as server_mod  # noqa: E402
from localcode_lib import system  # noqa: E402
from localcode_lib import util  # noqa: E402

cli.configure_session_env()

from localcode_lib.console import (  # noqa: E402,F401
    write_step, write_ok, write_info, write_skip, write_warn, fail,
    open_transcript, close_session_resources,
)

IS_WINDOWS = paths.IS_WINDOWS
SESSION_HOLD_ENV = cli.SESSION_HOLD_ENV or brand.get().env("SESSION_HOLD")

OPENCODE_REPO = "anomalyco/opencode"
RIPGREP_REPO = "BurntSushi/ripgrep"

# disk-space math
MARGIN = 1.15
SLACK_GB = 1.0

# OpenCode context/output limits
DEFAULT_CONTEXT_LIMIT = 131072
MAX_OUTPUT_LIMIT = 32768
MIN_OUTPUT_LIMIT = 256


# ----------------------------------------------------------------------------------------------------
# arguments
# ----------------------------------------------------------------------------------------------------

FAMILIES = ["flash-next", "qwen4", "qwen38-27b", "deepseek41"]


def parse_args():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("-CheckOnly", dest="check_only", action="store_true")
    parser.add_argument("-Family", dest="family", choices=FAMILIES)
    parser.add_argument("-Model", dest="model")
    parser.add_argument("-Context", dest="context", type=int)
    parser.add_argument("-Kv", dest="kv")
    parser.add_argument("-DataDir", dest="data_dir")
    parser.add_argument("-Port", dest="port", type=int)
    parser.add_argument("-NoLaunch", dest="no_launch", action="store_true")
    parser.add_argument("-StartOpencode", dest="start_opencode", action="store_true")
    parser.add_argument("-NoOpencode", dest="no_opencode", action="store_true")
    parser.add_argument("-NoAlias", dest="no_alias", action="store_true")
    parser.add_argument("-NoGui", dest="no_gui", action="store_true")
    parser.add_argument("-Update", dest="update", action="store_true")
    parser.add_argument("-Stop", dest="stop", action="store_true")
    parser.add_argument("-Status", dest="status", action="store_true")
    parser.add_argument("-Setup", dest="setup", action="store_true")
    parser.add_argument("-RotateApiKey", dest="rotate_api_key", action="store_true")
    parser.add_argument("-Isolation", dest="isolation", choices=util.ISOLATION_CHOICES)
    parser.add_argument("-EngineIsolation", dest="engine_isolation",
                        choices=util.ENGINE_ISOLATION_CHOICES)
    parser.add_argument("-Alias", dest="alias", action="store_true")
    parser.add_argument("-AliasShell", dest="alias_shell")
    parser.add_argument("-Help", "--help", "-h", dest="help", action="store_true")

    args, unknown = parser.parse_known_args()

    if args.port is not None and not constants.PORT_MIN <= args.port <= constants.PORT_MAX:
        parser.error("-Port must be between %d and %d" % (constants.PORT_MIN, constants.PORT_MAX))

    if args.context is not None and args.context < 0:
        parser.error("-Context must be 0 (the Basalt default) or a positive token count")

    if args.no_opencode and args.start_opencode:
        parser.error("-StartOpencode and -NoOpencode contradict each other")

    if unknown:
        parser.error("unrecognized option: %s" % unknown[0])

    return args


# ----------------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------------

def _safe_mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def saved_setup():
    saved = util.read_json(paths.SETUP_PATH)
    return saved if isinstance(saved, dict) else {}


def resolve_variant(state, spec):
    """The variant this run uses: -Family/-Model overrides, else the saved
    setup.json pair, else the best this PC can run."""
    saved = saved_setup()
    vram_mib = system.spec_vram_mib(spec)

    if state["family"] or state["model"]:
        candidates = system.get_candidates(state["family"], state["model"])
        return system.pick_best_variant(candidates, spec["ram_gb"], vram_mib) or candidates[0]

    variant = system.pick_variant_default("", "", saved, spec["ram_gb"], vram_mib)
    if variant:
        return variant

    return system.pick_best_variant(ADAPTER.model_table(), spec["ram_gb"], vram_mib)


def check_disk_space(variant, data_dir, console_mod):
    download_gb, extra_gb = ADAPTER.disk_footprint_gb(variant)
    need = download_gb * MARGIN + extra_gb + SLACK_GB

    free_gb = system.get_free_gb(data_dir or paths.APP_DIR)
    if free_gb < need:
        console_mod.fail(
            "not enough disk space: %s needs about %.0f GB free, %.0f GB are available"
            % (variant.get("title", variant["model"]), need, free_gb),
            "Free up space or point -DataDir at a bigger drive.")


def record_model_fingerprint(variant, data_dir):
    """Record size+mtime of the downloaded pack (the download itself was
    verified against the exact byte count from the HF API)."""
    recorded = util.read_json(paths.MODEL_INTEGRITY_PATH)
    if not isinstance(recorded, dict):
        recorded = {}
    tag = ADAPTER.variant_tag(variant)
    path = ADAPTER.model_path(variant, data_dir)
    try:
        stat = os.stat(path)
    except OSError:
        return
    recorded[tag] = {"path": path, "size": stat.st_size, "mtime": stat.st_mtime}
    try:
        os.makedirs(paths.APP_DIR, exist_ok=True)
        util.write_text_file(paths.MODEL_INTEGRITY_PATH, json.dumps(recorded, indent=2))
    except OSError:
        pass


def verify_model_fingerprint(variant, data_dir):
    recorded = util.read_json(paths.MODEL_INTEGRITY_PATH)
    if not isinstance(recorded, dict):
        return True
    entry = recorded.get(ADAPTER.variant_tag(variant))
    if not isinstance(entry, dict):
        return True
    path = ADAPTER.model_path(variant, data_dir)
    try:
        stat = os.stat(path)
    except OSError:
        return False
    return stat.st_size == entry.get("size") and abs(stat.st_mtime - entry.get("mtime", 0)) < 1.0


def opencode_version():
    state = util.read_json(paths.STATE_PATH)
    return (state or {}).get("OpenCodeVersion") or ""


def install_ripgrep():
    if os.path.isfile(paths.RG_EXE):
        return True
    release = util.install_tool_from_release(
        RIPGREP_REPO, None, paths.RG_ASSET_FILTER,
        "rg.exe" if IS_WINDOWS else "rg", paths.RG_EXE,
        "ripgrep", "install ripgrep from https://github.com/BurntSushi/ripgrep")
    if release:
        util.save_state({"RipgrepVersion": release.get("tag_name") or ""})
    return os.path.isfile(paths.RG_EXE)


def ensure_api_key(console_mod):
    """The server key: generate on first use, rotate on the 90-day window."""
    settings = server_mod.load_api_key_settings()
    key = server_mod.load_api_key()

    if not key:
        key = server_mod.rotate_api_key()
        if key:
            server_mod.save_api_key_settings(useApiKey=True,
                                             createdAt=int(time.time()))
            console_mod.write_ok("generated a new API key for the local server "
                                 "(stored in %s)" % paths.API_KEY_PATH)
            return key
        console_mod.write_warn("could not store an API key; the server will run without one")
        return None

    if settings.get("useApiKey") is False:
        return None

    created = util.get_int_setting(settings.get("createdAt"), 0)
    rotate_days = util.get_int_setting(settings.get("rotateDays"),
                                       server_mod.API_KEY_ROTATE_DEFAULT_DAYS)
    if created and rotate_days > 0 and time.time() - created > rotate_days * 86400:
        fresh = server_mod.rotate_api_key()
        if fresh:
            console_mod.write_ok("rotated the API key (older than %d days)" % rotate_days)
            return fresh

    return key


def ram_stability_summary(spec, variant, context_tokens, kv_quant):
    """The memory-stability summary with Basalt's published KV footprints."""
    configured = int(context_tokens or 0) or 8192  # 0 = Basalt's default context

    per_pos = bc_data.kv_bytes_per_position(variant.get("family"), kv_quant)
    kv_gb = None
    kv_baseline_gb = None
    if per_pos:
        kv_gb = round(per_pos * configured / (1024 ** 3), 1)
        default_kv = ADAPTER.default_kv(variant)
        base_per_pos = bc_data.kv_bytes_per_position(variant.get("family"), default_kv) or per_pos
        base_ctx = min(configured, ADAPTER.trained_context(variant))
        kv_baseline_gb = round(base_per_pos * base_ctx / (1024 ** 3), 1)

    system.ram_stability_report(spec, variant.get("model", ""),
                                variant.get("min_ram_gb") or 0,
                                configured, kv_quant, kv_gb, kv_baseline_gb)


# ----------------------------------------------------------------------------------------------------
# OpenCode wiring
# ----------------------------------------------------------------------------------------------------

def write_opencode_config(port, api_key, context_limit):
    """The generated opencode.json pointing OpenCode at the local Basalt
    endpoint. Owner-only on Windows like every secret-adjacent file."""
    health = server_mod.engine_health(port) or {}
    models = server_mod.engine_models(port)
    # the OpenCode model id must match what /v1/models reports; /health's
    # "model" names the pack inside the container, which is not the API id
    model_name = ""
    for m in models:
        model_name = str(m.get("id") or "").strip()
        if model_name:
            break
    if not model_name:
        fail("the server did not report a model id; is it fully loaded?",
             "Run bcode -Status to see the server's state.")

    context_limit = int(health.get("max_context") or context_limit or DEFAULT_CONTEXT_LIMIT)
    output_limit = max(MIN_OUTPUT_LIMIT, min(MAX_OUTPUT_LIMIT, context_limit // 4))

    display = model_name
    if len(display) > 60:
        display = display[:57] + "..."

    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "basalt": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "%s (local)" % brand.get().engine_display,
                "options": {
                    "baseURL": "http://127.0.0.1:%d/v1" % port,
                    "apiKey": api_key or "local",
                },
                "models": {
                    model_name: {
                        "name": "%s (local)" % display,
                        "limit": {"context": context_limit, "output": output_limit},
                    },
                },
            },
        },
        "model": "basalt/%s" % model_name,
        "small_model": "basalt/%s" % model_name,
        "enabled_providers": ["basalt"],
        "share": "disabled",
        "autoupdate": False,
    }

    try:
        os.makedirs(paths.APP_DIR, exist_ok=True)
        util.write_text_file(paths.OPENCODE_CFG, json.dumps(config, indent=2))
        server_mod.protect_private_file(paths.OPENCODE_CFG)
    except OSError as exc:
        fail("could not write the OpenCode config (%s)" % exc)

    return model_name


def launch_opencode(project_dir, api_key, port):
    """Run OpenCode in the project folder; returns when it exits."""
    env = dict(os.environ)
    env["OPENCODE_CONFIG"] = paths.OPENCODE_CFG
    # point OpenCode's config directory at our own app dir (strata-coder does
    # the same): otherwise OpenCode also reads the user's global
    # ~/.config/opencode config, and its provider/model settings win over the
    # generated one - requests then go somewhere else entirely (the first-run
    # 503 on 2026-12-10: the session used the user's Ollama at
    # host.docker.internal:11434 instead of the local Basalt server)
    env["OPENCODE_CONFIG_DIR"] = paths.APP_DIR
    cfg = util.read_json(paths.OPENCODE_CFG)
    if cfg is not None:
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(cfg)
    if os.path.isfile(paths.RG_EXE):
        rg_dir = os.path.dirname(paths.RG_EXE)
        env["PATH"] = rg_dir + os.pathsep + env.get("PATH", "")

    console.write_step("Starting OpenCode in %s" % project_dir)
    try:
        proc = subprocess.Popen([paths.OPENCODE_EXE, "--standalone", project_dir], env=env)
    except OSError as exc:
        fail("could not start OpenCode (%s)" % exc,
             "Run bcode -Setup to (re)install it.")
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except Exception:
            pass


# ----------------------------------------------------------------------------------------------------
# server lifecycle
# ----------------------------------------------------------------------------------------------------

def find_existing_server(requested_port, port_explicit):
    """(port, process) for an already-running server container, or (None, None)."""
    for proc in server_mod.server_processes():
        port = proc.get("port") or server_mod.server_port(proc)
        if port_explicit and port != requested_port:
            continue
        return port, proc
    return None, None


def start_server(install, port, api_key, host_bind_args=None):
    """Launch the server container; returns the Popen (or None when reusing
    an existing container)."""
    port_explicit = bool(RUN.get("port_specified"))
    existing_port, existing = find_existing_server(port, port_explicit)
    if existing and not host_bind_args:
        write_skip("the %s server is already running on port %d"
                   % (brand.get().engine_display, existing_port or port))
        return None, existing_port or port

    config_path = ADAPTER.write_config(install, {
        "variant": RUN["variant"],
        "data_dir": RUN["data_dir"],
        "context": RUN["context"],
        "kv": RUN["kv"],
        "port": port,
    })

    argv = ADAPTER.launch_command(install, config_path, port, host_bind_args,
                                  paths.API_KEY_PATH if api_key else None)

    os.makedirs(paths.LOG_DIR, exist_ok=True)
    log_path = os.path.join(paths.LOG_DIR, "server.log")
    try:
        if os.path.isfile(log_path):
            os.replace(log_path, os.path.join(paths.LOG_DIR, "server.prev.log"))
    except OSError:
        pass

    console.write_step("Starting the %s server on port %d (container)"
                       % (brand.get().engine_display, port))
    flags = 0
    if IS_WINDOWS:
        flags = subprocess.CREATE_NO_WINDOW
    try:
        with open(log_path, "ab") as log:
            proc = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=flags)
    except OSError as exc:
        fail("could not start the server container (%s)" % exc,
             "Check that Docker is running: docker info")

    return proc, port


def wait_server(proc, port):
    write_info("waiting for the model to load (a large pack can take several minutes)")
    if not server_mod.wait_server_ready(proc, port):
        util.show_log_tail(os.path.join(paths.LOG_DIR, "server.log"))
        fail("the %s server did not become ready on port %d" % (brand.get().engine_display, port),
             "Look at the log above, then run bcode -Stop and try again.")


def stop_server(console_mod=write_info):
    stopped = ADAPTER.stop_servers()
    if stopped:
        console_mod("stopped the %s server" % brand.get().engine_display)
    else:
        console_mod("no %s server process was found" % brand.get().engine_display)
    return stopped


# ----------------------------------------------------------------------------------------------------
# setup GUI dispatch
# ----------------------------------------------------------------------------------------------------

def run_setup_menu(state):
    """GUI -Setup: open the setup window in its own process and return True;
    the command finishes right away and the window lives on its own. False
    means the caller should use the console menu instead."""
    if state["no_gui"] or not cli.is_available():
        return False

    overrides = {}

    if state["family"] or state["model"]:
        overrides["variant"] = (state["family"], state["model"])
    if state["data_dir_specified"]:
        overrides["dataDir"] = state["data_dir"]
    if state["context_specified"]:
        overrides["context"] = state["context"]
    if state["kv_specified"]:
        overrides["kv"] = state["kv"]
    if state["port_specified"]:
        overrides["port"] = state["port"]
    if state["isolation_specified"]:
        overrides["isolation"] = state["isolation"]
    if state["engine_isolation_specified"]:
        overrides["engineIsolation"] = state["engine_isolation"]
    if state["opencode_specified"]:
        overrides["startOpencode"] = not state["no_opencode"]

    menu = cli.load_setup()
    cli.spawn_detached_gui(paths.MENU_PATH, {menu.CHILD_ENV: json.dumps(overrides)})

    write_step("Setup window opened in the background - this command finished; press OK in "
               "the window and the install runs in its own console window")
    return True


# ----------------------------------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------------------------------

RUN = {}  # this run's resolved answers, filled by the phases below


def main():
    if os.environ.get(SESSION_HOLD_ENV):
        cli.configure_session_env()
        cli.session_hold_gui()
        sys.exit(0)

    args = parse_args()
    cli.configure_session_env()

    state = {
        "family": args.family or "",
        "model": args.model or "",
        "context": args.context if args.context is not None else 0,
        "kv": args.kv or "",
        "data_dir": args.data_dir or "",
        "port": args.port if args.port is not None else bc_data.DEFAULT_PORT,
        "isolation": args.isolation or "",
        "isolation_specified": args.isolation is not None,
        "engine_isolation": args.engine_isolation or "",
        "engine_isolation_specified": args.engine_isolation is not None,
        "context_specified": args.context is not None,
        "kv_specified": args.kv is not None,
        "data_dir_specified": args.data_dir is not None,
        "port_specified": args.port is not None,
        "no_launch": args.no_launch,
        "no_opencode": args.no_opencode,
        "opencode_specified": args.no_opencode or args.start_opencode,
        "no_alias": args.no_alias,
        "no_gui": args.no_gui,
        "update": args.update,
        "check_only": args.check_only,
        "setup": args.setup,
        "rotate_api_key": args.rotate_api_key,
    }

    if state["isolation"] == "wsl" and not IS_WINDOWS:
        fail("the WSL isolation needs Windows; it runs the container inside Windows Subsystem for Linux.",
             "For the same wall on this system use docker or podman: bcode -Setup -Isolation docker")

    if state["engine_isolation"] == "wsl" and not IS_WINDOWS:
        fail("the WSL engine isolation needs Windows.",
             "For the same wall on this system use docker or podman: bcode -Setup -EngineIsolation docker")

    try:
        if args.help:
            cli.show_help()
            sys.exit(0)

        if args.alias:
            target = (args.alias_shell or "").strip().lower() or "auto"
            shell = {
                "auto": None, "cmd": "cmd", "powershell": "powershell", "ps": "powershell",
                "pwsh": "powershell", "bash": "bash", "git-bash": "bash", "gitbash": "bash",
                "zsh": "zsh",
            }.get(target)

            if target == "auto":
                shell = cli.get_calling_shell()
            elif shell is None:
                fail("unknown alias target '%s'" % args.alias_shell,
                     "Valid targets: cmd, powershell, bash, zsh.")

            if shell in ("cmd", "powershell") and not IS_WINDOWS:
                fail("the '%s' alias target is only available on Windows." % shell,
                     "Use bash or zsh on this system.")

            alias_ok, alias_reason = cli.install_alias(shell)
            if not alias_ok:
                fail("could not add the %s shortcut (%s)" % (brand.get().alias, alias_reason))
            sys.exit(0)

        if args.stop:
            write_step("Stopping the %s server" % brand.get().engine_display)
            stop_server()
            sys.exit(0)

        if args.status:
            port = args.port if args.port is not None else util.saved_setup_port(
                saved_setup(), bc_data.DEFAULT_PORT)
            status = cli.load_companion(paths.STATUS_PATH, "bc_status_panel",
                                        "to show the status panel")
            status.run_status(sys.modules[__name__], port, args.no_gui)
            sys.exit(0)

        # ------------------------------------------------------------------
        # transcript
        # ------------------------------------------------------------------
        try:
            os.makedirs(paths.LOG_DIR, exist_ok=True)
            logs = sorted(glob.glob(os.path.join(paths.LOG_DIR, "run-*.log")),
                          key=_safe_mtime, reverse=True)
            for stale in logs[constants.LOG_KEEP - 1:]:
                try:
                    os.remove(stale)
                except OSError:
                    pass
            open_transcript(os.path.join(paths.LOG_DIR, "run-%s.log" % time.strftime("%Y%m%d-%H%M%S")))
        except Exception as exc:
            write_warn("run logging is off: could not create the log (%s)" % exc)

        # ------------------------------------------------------------------
        # hardware gates
        # ------------------------------------------------------------------
        spec = system.get_system_spec()

        gates = ADAPTER.hardware_gates(spec)
        bad = [g for g in gates if not g[0]]
        if bad and not args.check_only:
            ok, message, hint = bad[0]
            fail(message, hint)
        for ok, message, _hint in gates:
            (write_ok if ok else write_warn)(message)

        if args.check_only:
            write_step("This PC")
            write_info("%s, %s GB RAM, %s" % (spec.get("os", "?"), spec.get("ram_gb", 0),
                                              spec.get("cpu", "?")))
            gpu = spec.get("gpu")
            if gpu:
                write_info("GPU: %s (%d MB, driver %s, compute cap %.1f)"
                           % (gpu["name"], gpu["vram_mib"], gpu["driver"], gpu["compute_cap"]))
            variant = resolve_variant(state, spec)
            if variant:
                grade, note = system.grade_variant(variant, spec["ram_gb"],
                                                   system.spec_vram_mib(spec))
                write_step("Chosen model")
                write_info("%s  [%s%s]" % (variant["title"], grade,
                                           (": " + note) if note else ""))
            write_step("Installs")
            install = ADAPTER.discover_install()
            write_info("%s: %s" % (brand.get().engine_display,
                                   install["image"] if install else "not installed"))
            write_info("OpenCode: %s" % (opencode_version() or "not installed"))
            write_info("ripgrep: %s" % ("installed" if os.path.isfile(paths.RG_EXE) else "not installed"))
            sys.exit(0)

        # ------------------------------------------------------------------
        # setup parameters (menu or saved/flagged)
        # ------------------------------------------------------------------
        saved = saved_setup()

        if args.setup and run_setup_menu(state):
            close_session_resources()
            sys.exit(0)

        if args.setup or not saved:
            config = cli.prompt_setup_params(spec, state)
        else:
            config = dict(saved)
            if state["family"] or state["model"]:
                variant = resolve_variant(state, spec)
                if variant:
                    config["family"] = variant["family"]
                    config["model"] = variant["model"]
            if state["context_specified"]:
                config["context"] = state["context"]
            if state["kv_specified"]:
                config["kv"] = state["kv"]
            if state["data_dir_specified"]:
                config["dataDir"] = state["data_dir"]
            if state["port_specified"]:
                config["port"] = state["port"]
            if state["isolation_specified"]:
                config["isolation"] = state["isolation"]
            if state["engine_isolation_specified"]:
                config["engineIsolation"] = state["engine_isolation"]
            if state["opencode_specified"]:
                config["startOpencode"] = not state["no_opencode"]

        variant = None
        for candidate in ADAPTER.model_table():
            if candidate["family"] == config.get("family") and candidate["model"] == config.get("model"):
                variant = candidate
                break
        if not variant:
            fail("the saved model (%s/%s) is not in this version's model table"
                 % (config.get("family"), config.get("model")),
                 "Run bcode -Setup to pick one again.")

        data_dir = config.get("dataDir") or util.default_model_folder(config)
        context_tokens = util.get_int_setting(config.get("context"), 0)
        kv_quant = str(config.get("kv") or ADAPTER.default_kv(variant))
        port = util.get_int_setting(config.get("port"), bc_data.DEFAULT_PORT)
        start_opencode = config.get("startOpencode") is not False and not state["no_opencode"]

        RUN.update({"variant": variant, "data_dir": data_dir, "context": context_tokens,
                    "kv": kv_quant, "port": port, "start_opencode": start_opencode,
                    "port_specified": state["port_specified"], "spec": spec})

        # ------------------------------------------------------------------
        # disk space
        # ------------------------------------------------------------------
        check_disk_space(variant, data_dir, console)

        # ------------------------------------------------------------------
        # engine install (the server container image)
        # ------------------------------------------------------------------
        install = ADAPTER.discover_install()
        if not install:
            install = ADAPTER.install(ADAPTER.pinned_version, console, util, paths)
            util.save_state({"BasaltVersion": install["version"],
                             "BasaltImage": install["image"]})
        else:
            write_ok("%s %s is installed" % (brand.get().engine_display, install["version"]))

        # ------------------------------------------------------------------
        # model download
        # ------------------------------------------------------------------
        if ADAPTER.model_present(variant, data_dir):
            if verify_model_fingerprint(variant, data_dir):
                write_ok("the model is already downloaded (%s)" % data_dir)
            else:
                write_warn("the model file changed since it was recorded; re-checking its size")
                ADAPTER.download_model(variant, data_dir, console, util)
        else:
            ADAPTER.download_model(variant, data_dir, console, util)
        record_model_fingerprint(variant, data_dir)

        # ------------------------------------------------------------------
        # OpenCode + ripgrep
        # ------------------------------------------------------------------
        if start_opencode:
            if not os.path.isfile(paths.OPENCODE_EXE):
                write_step("Installing OpenCode")
                release = util.install_tool_from_release(
                    OPENCODE_REPO, None,
                    ("opencode-windows-x64%s.zip" if IS_WINDOWS else "opencode-linux-x64%s.tar.gz")
                    % ("-baseline" if spec.get("avx2") is False else ""),
                    "opencode.exe" if IS_WINDOWS else "opencode",
                    paths.OPENCODE_EXE, "opencode",
                    "install OpenCode from https://opencode.ai")
                if not release:
                    fail("could not install OpenCode")
                util.save_state({"OpenCodeVersion": release.get("tag_name") or ""})
            else:
                write_skip("OpenCode is already installed")

            if not install_ripgrep():
                write_warn("ripgrep could not be installed; OpenCode's content search will be slower")
            else:
                write_ok("ripgrep is ready")

        # ------------------------------------------------------------------
        # memory stability summary
        # ------------------------------------------------------------------
        ram_stability_summary(spec, variant, context_tokens, kv_quant)

        if args.setup:
            write_step("Setup complete")
            write_info("run %s to start working" % brand.get().alias)
            close_session_resources()
            sys.exit(0)

        # ------------------------------------------------------------------
        # API key
        # ------------------------------------------------------------------
        api_key = None
        if args.rotate_api_key:
            api_key = server_mod.rotate_api_key()
            if api_key:
                write_ok("rotated the API key")
            else:
                fail("could not rotate the API key")
        else:
            api_key = ensure_api_key(console)

        # ------------------------------------------------------------------
        # start the server
        # ------------------------------------------------------------------
        proc, port = start_server(install, port, api_key)
        wait_server(proc, port)
        write_ok("the %s server is ready on http://127.0.0.1:%d/v1"
                 % (brand.get().engine_display, port))

        if args.no_launch:
            write_info("the server stays running; stop it with: %s -Stop" % brand.get().alias)
            close_session_resources()
            sys.exit(0)

        # ------------------------------------------------------------------
        # OpenCode, or the session-hold window
        # ------------------------------------------------------------------
        if start_opencode:
            model_name = write_opencode_config(port, api_key, context_tokens)
            write_ok("configured OpenCode for model %s" % model_name)
            try:
                launch_opencode(os.getcwd(), api_key, port)
            finally:
                write_step("Stopping the %s server" % brand.get().engine_display)
                stop_server(write_info)
        else:
            # hand the run over to a detached hold window; the container keeps
            # serving and its Close button stops it
            cli.spawn_detached_gui(paths.SCRIPT_PATH,
                                   {SESSION_HOLD_ENV: json.dumps({"port": port})})
            write_step("%s is running" % brand.get().engine_display)
            write_info("endpoint: http://127.0.0.1:%d/v1 (OpenAI / Anthropic compatible)" % port)
            write_info("the window that opened holds the server; its Close button stops it")
            close_session_resources()
            sys.exit(0)

    except SystemExit:
        close_session_resources()
        raise
    except KeyboardInterrupt:
        close_session_resources()
        write_warn("interrupted by user; stopping the server if this run started it")
        try:
            stop_server(write_info)
        except Exception:
            pass
        sys.exit(1)
    except Exception as exc:
        close_session_resources()
        try:
            stop_server(write_info)
        except Exception:
            pass
        fail("unexpected error: %s" % exc,
             "Run the script again; the run log in %s has the details." % paths.LOG_DIR)


if __name__ == "__main__":
    main()
