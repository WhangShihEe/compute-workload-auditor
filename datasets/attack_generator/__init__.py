"""The attack generator: writes reviewed dataset entries from an honest entry (docs/attack-generator.md).

    from attack_generator import load_settings, generate, preview
    from attack_generator.backends import make_backend

The command line is datasets/cwa_generate.py.
"""
from .families import ATTACK, FAMILIES
from .pipeline import GeneratorError, generate, load_settings, preview

__all__ = ["ATTACK", "FAMILIES", "GeneratorError", "generate", "load_settings", "preview"]
