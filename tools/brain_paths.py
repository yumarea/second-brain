"""Shared engine and data directory resolution for second-brain."""

import os


HOME = os.path.expanduser("~")
ENGINE_DIR = os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BRAIN_ENV_FILE = os.path.join(HOME, ".config", "brain", "env")


def _read_env_file(path=BRAIN_ENV_FILE):
    values = {}
    if not os.path.exists(path):
        return values
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            for line in stream:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return values


def resolve_engine_dir():
    env_val = os.environ.get("BRAIN_ENGINE_DIR")
    if env_val:
        return os.path.realpath(os.path.expanduser(env_val))
    cfg = _read_env_file()
    if cfg.get("BRAIN_ENGINE_DIR"):
        return os.path.realpath(os.path.expanduser(cfg["BRAIN_ENGINE_DIR"]))
    return ENGINE_DIR


def resolve_data_dir(default_dir=None):
    for var in ("BRAIN_DATA_DIR", "BRAIN_ROOT"):
        val = os.environ.get(var)
        if val:
            return os.path.realpath(os.path.expanduser(val))
    cfg = _read_env_file()
    for var in ("BRAIN_DATA_DIR", "BRAIN_ROOT"):
        if cfg.get(var):
            return os.path.realpath(os.path.expanduser(cfg[var]))
    if default_dir:
        return os.path.realpath(os.path.expanduser(default_dir))
    if os.path.isdir(os.path.join(ENGINE_DIR, "kb")):
        return ENGINE_DIR
    return os.path.realpath(os.path.join(HOME, "brain"))
