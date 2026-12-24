"""Training utilities supporting offline audits."""

from .trainer import CheckpointConfig, Trainer, TrainerConfig

# Preserve the historical ``ExtendedTrainer`` alias for downstream imports. This mirrors
# the public API exposed by :mod:`src.training.trainer` while remaining resilient if the
# alias is ever dropped from the underlying module.
ExtendedTrainer = Trainer

try:
    from . import engine_hf_trainer
except (ImportError, AttributeError, ModuleNotFoundError, RuntimeError):
    # engine_hf_trainer is optional; its absence must not poison the training facade.
    pass

__all__ = [
    "CheckpointConfig",
    "ExtendedTrainer",
    "Trainer",
    "TrainerConfig",
]
