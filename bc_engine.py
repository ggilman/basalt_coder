# BasaltAdapter: the Basalt engine behind localcode_lib's EngineAdapter seam.
#
# Server hosting is the container route (decision 2026-12-10): Basalt's Windows
# engine needs CUDA 13 runtime DLLs that are neither in the release archive nor
# pip-installable for cu13, so the server runs in a container built on
# nvidia/cuda:13.x-runtime with the digest-verified release archive layered in
# (mirrors Basalt's own Dockerfile final stage, minus the from-source build).
# That also means: no host CUDA toolkit, no host venv, no host release tree.

import json
import os
import shutil
import subprocess

import bc_data
from localcode_lib import brand as _brand
from localcode_lib import console
from localcode_lib import context
from localcode_lib import engine as engine_base
from localcode_lib import paths
from localcode_lib import system
from localcode_lib import util

ENGINE_REPO = "jesdga95/basalt"
PINNED_VERSION = "v0.7.2"

# container-side layout (fixed, matches the image's Dockerfile)
CONTAINER_CONFIG = "/data/basalt_config.json"
CONTAINER_MODELS = "/models"
CONTAINER_PORT = 8080

# the CUDA runtime base for the server image; Basalt 0.7.x releases are built
# with CUDA 13.0.2 on x64/arm64-linux
CUDA_BASE_IMAGE = "nvidia/cuda:13.0.2-runtime-ubuntu24.04"

DOCKERFILE_TEXT = """# basalt_coder: the Basalt server image. Mirrors Basalt's own Dockerfile final
# stage but layers the digest-verified release archive instead of building from
# source. The archive tree sits in ./package next to this file.
FROM {cuda_base}

RUN apt-get update \\
    && apt-get install -y --no-install-recommends \\
        ca-certificates \\
        python3 \\
        python3-venv \\
        python3-pip \\
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/basalt

COPY package/ /opt/basalt/

RUN python3 -m venv .venv \\
    && .venv/bin/pip install --no-cache-dir -r requirements.txt

ENV HOME=/data \\
    PYTHONUNBUFFERED=1 \\
    PATH=/opt/basalt/bin:$PATH

EXPOSE {container_port}

ENTRYPOINT ["basalt", "serve", "--config", "{container_config}", "--host", "0.0.0.0"]
"""

CONTAINER_NAME = None  # set at import from the brand


def _container_name():
    return _brand.get().product + "-engine"


def _image_tag(version):
    # the tag keeps the version's own form ("v0.7.2"), sanitized for docker
    return _brand.get().product + "-engine:" + util.sanitize_version_tag(version)


def _platform_suffix():
    """The release-asset suffix for the CONTAINER (always a Linux build):
    linux x64 on x86-64 hosts, linux arm64 on Arm64 hosts."""
    import platform as _platform
    machine = (_platform.machine() or "").lower()
    if machine in ("aarch64", "arm64"):
        return "linux-arm64"
    return "linux-x64"


def _archive_asset_name(version):
    return "basalt-%s-%s.tar.gz" % (version, _platform_suffix())


def docker_ok():
    """(ok, detail) for the docker CLI and its daemon."""
    if not shutil.which("docker"):
        return False, "docker was not found on this PC"
    try:
        proc = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                              capture_output=True, text=True, timeout=30,
                              creationflags=util.no_window_flags())
    except (OSError, subprocess.SubprocessError) as exc:
        return False, "docker could not be reached (%s)" % exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return False, "the docker daemon is not running" + ((": " + detail[0]) if detail else "")
    return True, proc.stdout.strip()


def _docker(args, timeout=1800):
    return subprocess.run(["docker"] + list(args),
                          capture_output=True, text=True, errors="replace",
                          timeout=timeout, creationflags=util.no_window_flags())


class BasaltAdapter(engine_base.EngineAdapter):

    engine_repo = ENGINE_REPO
    pinned_version = PINNED_VERSION

    # --- identity / model table -------------------------------------------

    def latest_engine_version(self, util_mod):
        release = util_mod.get_latest_release(self.engine_repo, timeout=10, quiet=True)
        tag = (release or {}).get("tag_name") if isinstance(release, dict) else None
        return tag if util_mod.is_safe_version(tag) else None

    def model_table(self):
        return bc_data.VARIANTS

    def variant_tag(self, variant):
        return ("%s-%s" % (variant["family"], variant["model"])).lower()

    def trained_context(self, variant):
        return bc_data.variant_trained_context(variant)

    def context_choices(self):
        return [(value, label) for value, label in bc_data.CONTEXT_CHOICES]

    def kv_choices(self, variant):
        return bc_data.KV_CHOICES_BY_FAMILY.get(variant.get("family")) or [("fp16", "fp16")]

    def default_kv(self, variant):
        return bc_data.default_kv_for(variant or {})

    def default_context(self):
        return 0  # Basalt's default: the engine picks 8,192

    def default_port(self):
        return bc_data.DEFAULT_PORT

    # --- model files ---------------------------------------------------------

    def model_path(self, variant, data_dir):
        return os.path.join(data_dir, variant["pack_file"])

    def model_present(self, variant, data_dir):
        path = self.model_path(variant, data_dir)
        try:
            return os.path.isfile(path) and os.path.getsize(path) == int(variant.get("file_size") or 0)
        except OSError:
            return os.path.isfile(path)

    def variant_present(self, variant, data_dir=None, saved=None):
        """True when the pack is already downloaded where setup points."""
        from localcode_lib import util as util_mod
        if data_dir and self.model_present(variant, data_dir):
            return True
        # also check the saved/last-used model folder
        if saved is None:
            saved = util_mod.read_json(paths.SETUP_PATH)
        folder = util_mod.default_model_folder(saved if isinstance(saved, dict) else {})
        try:
            return bool(folder) and self.model_present(variant, folder)
        except Exception:
            return False

    def find_local_model_files(self, variant, data_dir):
        path = self.model_path(variant, data_dir)
        return [path] if os.path.isfile(path) else []

    def disk_footprint_gb(self, variant):
        return (float(variant.get("download_gb") or 0), 0.0)

    def download_model(self, variant, data_dir, console_mod, util_mod):
        """Fetch the .basalt pack from Hugging Face into data_dir.

        HF does not publish sha256 for LFS files, so integrity rests on the
        exact byte size from the HF API (checked before and after) plus the
        local fingerprinting in model_integrity.json."""
        url = "https://huggingface.co/%s/resolve/main/%s" % (variant["repo"], variant["pack_file"])
        out_file = self.model_path(variant, data_dir)
        expected_size = int(variant.get("file_size") or 0)

        if self.model_present(variant, data_dir):
            console_mod.write_info("the model is already fully downloaded")
            return out_file

        os.makedirs(data_dir, exist_ok=True)

        # a partial/foreign file at the target would fail the size check below
        if os.path.isfile(out_file):
            try:
                local_size = os.path.getsize(out_file)
            except OSError:
                local_size = 0
            if expected_size and local_size != expected_size:
                console_mod.write_warn("the existing model file has the wrong size; re-downloading")
                os.remove(out_file)
            elif expected_size and local_size == expected_size:
                console_mod.write_info("the model is already fully downloaded")
                return out_file

        console_mod.write_step("Downloading %s (%.1f GB)" % (variant["title"], variant.get("download_gb") or 0))
        try:
            util_mod.download_file(url, out_file)
        except Exception as exc:
            raise RuntimeError("could not download %s (%s)" % (variant["pack_file"], exc))

        if expected_size:
            try:
                actual = os.path.getsize(out_file)
            except OSError as exc:
                raise RuntimeError("could not verify the downloaded model (%s)" % exc)
            if actual != expected_size:
                raise RuntimeError("the download of %s is incomplete (%d of %d bytes)"
                                   % (variant["pack_file"], actual, expected_size))
        return out_file

    # --- engine install (container route) ------------------------------------

    def install(self, version, console_mod, util_mod, paths_mod, progress=None):
        """Build the Basalt server image from the digest-verified release
        archive. Returns the install dict {version, image, container_name,
        archive_dir}. Idempotent: an existing image for the version short-
        circuits the build."""
        br = _brand.get()
        image = _image_tag(version)
        container = _container_name()

        ok, detail = docker_ok()
        if not ok:
            raise RuntimeError("the %s server runs in a container: %s. "
                               "Install Docker Desktop (with WSL2) and start it, "
                               "then run this again." % (br.engine_display, detail))

        # already built?
        try:
            proc = _docker(["image", "inspect", image], timeout=60)
            if proc.returncode == 0:
                console_mod.write_ok("%s %s is already installed" % (br.engine_display, version))
                return {"version": version, "image": image, "container_name": container,
                        "archive_dir": None}
        except (OSError, subprocess.SubprocessError):
            pass

        # fetch the release archive (the CONTAINER's platform build, not the host's)
        asset_name = _archive_asset_name(version)
        release = util_mod.get_release_by_tag(self.engine_repo, version)
        asset = None
        for candidate in ((release or {}).get("assets") or []):
            if isinstance(candidate, dict) and candidate.get("name") == asset_name:
                asset = candidate
                break
        if not asset:
            raise RuntimeError("%s release %s has no %s asset" % (br.engine_display, version, asset_name))

        download_url = str(asset.get("browser_download_url") or "")
        digest = util_mod.asset_digest_sha256(asset)
        if not download_url:
            raise RuntimeError("the %s release asset has no download URL" % br.engine_display)

        archive_dir = os.path.join(paths_mod.APP_DIR, "%s-image-%s" % (br.engine_key, util_mod.sanitize_version_tag(version)))
        package_dir = os.path.join(archive_dir, "package")
        archive_path = os.path.join(archive_dir, asset_name)

        console_mod.write_step("Fetching the %s %s release archive" % (br.engine_display, version))
        util_mod.download_file(download_url, archive_path, digest)

        console_mod.write_step("Preparing the %s server image" % br.engine_display)
        shutil.rmtree(package_dir, ignore_errors=True)
        os.makedirs(package_dir, exist_ok=True)

        # tar -x on Windows 10+ and every Linux has it; strip the top folder
        proc = subprocess.run(["tar", "-xzf", archive_path, "-C", package_dir, "--strip-components=1"],
                              capture_output=True, text=True, timeout=1800,
                              creationflags=util_mod.no_window_flags())
        if proc.returncode != 0:
            raise RuntimeError("could not unpack the release archive (%s)"
                               % (proc.stderr or "").strip()[:400])

        # docs are not needed at run time; the image stays smaller without them
        docs_dir = os.path.join(package_dir, "docs")
        if os.path.isdir(docs_dir):
            shutil.rmtree(docs_dir, ignore_errors=True)

        with open(os.path.join(archive_dir, "Dockerfile"), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(DOCKERFILE_TEXT.format(
                cuda_base=CUDA_BASE_IMAGE,
                container_port=CONTAINER_PORT,
                container_config=CONTAINER_CONFIG))

        console_mod.write_info("building the image (first time takes a few minutes; pip installs the server's requirements)")
        proc = _docker(["build", "-t", image, archive_dir], timeout=5400)
        if proc.returncode != 0:
            tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-15:])
            raise RuntimeError("the image build failed:\n%s" % tail)

        console_mod.write_ok("built %s" % image)
        return {"version": version, "image": image, "container_name": container,
                "archive_dir": archive_dir}

    def discover_install(self):
        """Locate an installed Basalt server image (state.json first, then
        docker's local images for our tag pattern)."""
        state = util.read_json(paths.STATE_PATH)
        version = state.get("BasaltVersion") if isinstance(state, dict) else None
        if version and util.is_safe_version(version):
            image = _image_tag(version)
            try:
                proc = _docker(["image", "inspect", image], timeout=60)
                if proc.returncode == 0:
                    return {"version": version, "image": image,
                            "container_name": _container_name(), "archive_dir": None}
            except (OSError, subprocess.SubprocessError):
                pass
        # no usable state: any locally built image of ours counts (newest tag)
        try:
            proc = _docker(["images", _brand.get().product + "-engine",
                            "--format", "{{.Tag}}"], timeout=60)
            if proc.returncode == 0:
                tags = [t.strip() for t in (proc.stdout or "").splitlines()
                        if t.strip() and t.strip() != "<none>" and util.is_safe_version(t.strip())]
                if tags:
                    tags.sort(key=util.version_tuple, reverse=True)
                    version = tags[0]
                    return {"version": version, "image": _image_tag(version),
                            "container_name": _container_name(), "archive_dir": None}
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    def engine_binaries(self):
        return ["basalt", "basalt-bench", "basalt-probe", "basalt-vision"]

    # --- engine config ---------------------------------------------------------

    def config_path(self):
        return os.path.join(paths.APP_DIR, "run", "basalt_config.json")

    def expected_config(self, variant, answers):
        """The config dict Basalt should run with, for drift comparison and
        writing. Basalt standard settings: resident-experts on (Flash-Next
        only, where the flag exists), context omitted when 0 (the engine's
        default), KV from the answers."""
        engine = {"resident-experts": True} if variant["family"] == bc_data.FAMILY_FLASH_NEXT else {}
        context_tokens = int(answers.get("context") or 0)
        if context_tokens > 0:
            engine["max-context"] = context_tokens
        return {
            "version": 2,
            "models": [{
                "model": "%s/%s" % (CONTAINER_MODELS, variant["pack_file"]),
                "kv": answers.get("kv") or self.default_kv(variant),
            }],
            "engine": engine,
            "server": {"port": CONTAINER_PORT},
        }

    def write_config(self, install, answers):
        """Write basalt_config.json for the server container; return its path.
        `answers`: variant, data_dir, context, kv, port."""
        variant = answers["variant"]
        config = self.expected_config(variant, answers)
        path = self.config_path()
        util.write_text_file(path, json.dumps(config, indent=2))
        return path

    def config_drift(self, config_path, answers):
        variant = answers["variant"]
        current = util.read_json(config_path)
        return current != self.expected_config(variant, answers)

    def config_valid(self, config_path):
        config = util.read_json(config_path)
        if not isinstance(config, dict) or config.get("version") != 2:
            return False
        models = config.get("models")
        if not isinstance(models, list) or not models:
            return False
        data_dir = self.current_data_dir()
        for entry in models:
            if not isinstance(entry, dict):
                return False
            model = str(entry.get("model") or "")
            if not model.startswith(CONTAINER_MODELS + "/"):
                return False
            host_path = os.path.join(data_dir, os.path.basename(model))
            if not os.path.isfile(host_path):
                return False
        return True

    def config_path_targets(self, config_path):
        """host-side paths the config references (model packs in the data dir)"""
        config = util.read_json(config_path)
        data_dir = self.current_data_dir()
        targets = []
        for entry in ((config or {}).get("models") or []):
            if isinstance(entry, dict) and entry.get("model"):
                targets.append(os.path.join(data_dir, os.path.basename(str(entry["model"]))))
        return targets

    def current_data_dir(self):
        saved = util.read_json(paths.SETUP_PATH)
        return util.default_model_folder(saved if isinstance(saved, dict) else {})

    # --- server ------------------------------------------------------------------

    def run_dir(self):
        return os.path.join(paths.APP_DIR, "run")

    def launch_command(self, install, config_path, port, host_bind_args, api_key_path):
        """The docker run argv. host_bind_args carries the host-side bind
        ('' / ['0.0.0.0'] / the Docker bridge gateway) from the sandbox layer."""
        data_dir = self.current_data_dir()
        container = install["container_name"]
        image = install["image"]

        # the run dir holds the config (and later the engine's per-model cache,
        # HOME=/data in the image); models mount read-only at /models
        os.makedirs(self.run_dir(), exist_ok=True)
        os.makedirs(data_dir, exist_ok=True)

        # publish the port on the requested host address; 8080 inside the container
        host_ip = "127.0.0.1"
        for arg in (host_bind_args or []):
            value = str(arg)
            if value and value[0].isdigit():
                host_ip = value
        publish = ["-p", "%s:%d:%d" % (host_ip, int(port), CONTAINER_PORT)]

        args = ["run", "--rm", "--name", container,
                "--gpus", "all"]
        args += publish
        args += ["-v", self.run_dir().replace("\\", "/") + ":/data"]
        args += ["-v", os.path.abspath(data_dir).replace("\\", "/") + ":/models:ro"]

        if api_key_path and os.path.isfile(api_key_path):
            args += ["-v", os.path.abspath(api_key_path).replace("\\", "/") + ":/data/api_key:ro"]

        # anything after the image is appended to the entrypoint: --api-key-file
        if api_key_path and os.path.isfile(api_key_path):
            args += [image, "--api-key-file", "/data/api_key"]
        else:
            args += [image]
        return ["docker"] + args

    def launch_env(self, config_path, extra=None):
        return {}

    def health_is_ours(self, health):
        return isinstance(health, dict) and health.get("service") == "basalt"

    def health_ready(self, health):
        # `basalt serve` listens before the weights load, and /v1/models lists
        # every configured model loaded or not - so a model listing says
        # nothing about the load, and the generic heuristic would declare the
        # server ready while the weights are still streaming in (OpenCode then
        # opens mid-load). /health's loaded flag is the verdict: the weights
        # are resident once it is true.
        return bool(health.get("loaded"))

    def server_process_names(self):
        # container route: discovery goes through find_server_processes()
        return ["docker.exe"]

    def server_process_matches(self, cmdline):
        return False

    def find_server_processes(self):
        """Our server is the container with our fixed name; report it as a
        pseudo-process so the shared wait/stop logic works."""
        container = _container_name()
        try:
            proc = _docker(["ps", "--filter", "name=" + container,
                            "--format", "{{.ID}}\t{{.Names}}\t{{.Ports}}"], timeout=30)
        except (OSError, subprocess.SubprocessError):
            return []
        found = []
        for line in (proc.stdout or "").splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and container in parts[1]:
                port = 0
                if len(parts) >= 3:
                    # "...->8080/tcp" or "0.0.0.0:8090->8080/tcp": the HOST port
                    import re as _re
                    match = _re.search(r":(\d+)->%d/" % CONTAINER_PORT, parts[2])
                    if match:
                        port = int(match.group(1))
                found.append({"pid": 0, "command": "docker container " + container,
                              "container": parts[0], "port": port})
        return found

    def stop_servers(self, port=None):
        """docker stop our container(s); count stopped for the shared callers"""
        container = _container_name()
        stopped = 0
        try:
            proc = _docker(["stop", container], timeout=120)
            if proc.returncode == 0:
                stopped = 1
        except (OSError, subprocess.SubprocessError):
            pass
        return stopped

    # --- hardware ------------------------------------------------------------------

    def hardware_gates(self, spec):
        """Basalt needs an NVIDIA Blackwell card (sm_120 on x64, sm_121 on
        Arm64), a recent driver, and a running Docker daemon."""
        gates = []
        gpu = (spec or {}).get("gpu")

        if not gpu:
            gates.append((False, "no NVIDIA GPU was found",
                          "Basalt runs on NVIDIA Blackwell GPUs (RTX 50-series and newer)"))
        else:
            cap = float(gpu.get("compute_cap") or 0)
            if cap < 12.0:
                gates.append((False, "the GPU is compute capability %.1f; Basalt needs Blackwell (12.0 or 12.1)" % cap,
                              "Basalt runs on NVIDIA Blackwell GPUs (RTX 50-series and newer)"))
            vram = int(gpu.get("vram_mib") or 0)
            if vram < 8192:
                gates.append((False, "the GPU has only %d MB of VRAM; Basalt needs 8 GB or more"
                              % (vram // 1024), "pick a smaller model family or a bigger card"))
            driver = str(gpu.get("driver") or "")
            major = driver.split(".")[0] if driver else ""
            if major.isdigit() and int(major) < 580:
                gates.append((False, "the driver is %s; Basalt's CUDA 13 build needs the R580 branch or newer"
                              % driver, "update the NVIDIA driver, then run this again"))

        ok, detail = docker_ok()
        if not ok:
            gates.append((False, "the docker daemon is not running (%s)" % detail,
                          "Start Docker Desktop (WSL2 backend) and run this again"))
        else:
            gates.append((True, "docker %s is running" % detail, ""))

        return gates

    def smart_app_control_hint(self):
        return ("The %s engine (basalt.exe) is not code-signed, so Smart App Control blocks it. "
                "Turn it off in Windows Security > App & browser control > Smart App Control settings, "
                "then run this script again." % _brand.get().engine_display)

    def extra_block_watch_dirs(self):
        return []

    # --- isolation & offline ----------------------------------------------------------

    def sandbox_engine_image(self):
        # the isolation container IS the normal server container on this engine
        return None

    def sandbox_dockerfile(self):
        return DOCKERFILE_TEXT.format(cuda_base=CUDA_BASE_IMAGE,
                                      container_port=CONTAINER_PORT,
                                      container_config=CONTAINER_CONFIG)

    def stage_linux_engine(self, dest_dir, console_mod, util_mod):
        # container route: nothing to stage on the host; the image carries it
        return None

    def offline_engine_assets(self, install):
        # the offline bundle carries the release archive + Dockerfile + package
        archive_dir = install.get("archive_dir")
        if archive_dir and os.path.isdir(archive_dir):
            return [archive_dir]
        return []
