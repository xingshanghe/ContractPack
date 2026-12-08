"""ContractPack: structure-first, evidence-anchored parsing engine for large contracts."""

from contractpack.config import Config, load_config
from contractpack.engine import Engine, EngineConfig

__version__ = "0.1.0"

__all__ = ["Config", "Engine", "EngineConfig", "__version__", "load_config"]
