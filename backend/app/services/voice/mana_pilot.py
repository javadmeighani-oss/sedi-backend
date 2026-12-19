"""Optional Mana initialization for the separate pilot image."""
import logging
from pathlib import Path

from . import tts

logger = logging.getLogger(__name__)


def prepare_mana_pilot() -> str:
    configured = tts.mana_pilot_assets()
    if not configured:
        return "disabled"

    from .mana_trial import ManaTrial

    try:
        root = Path(configured)
        if root.is_absolute() and tts.start_local_trial(
            ManaTrial.from_local(root / "mana", root / "ge"), prepare_phrases=True,
        ):
            logger.info("Mana voice pilot ready")
            return "ready"
    except Exception:
        # Error paths and exceptions can include deployment details. Log status only.
        pass
    logger.warning("Mana voice pilot unavailable")
    return "unavailable"
