"""Pytest plugin that makes an older test harness run on the Home Assistant under test.

``pytest-homeassistant-custom-component`` follows Home Assistant release by release, and
its latest release when this was written (0.13.375) is built for 2026.10.4, while this
integration targets 2026.11. Two things in 2026.11 break its import, and this plugin
(loaded with ``-p ha_first``, see pyproject.toml) fixes both. It does nothing harmful
with a harness that matches Home Assistant, and can be deleted once one exists.

1. Home Assistant 2026.11 aliases ``httpx`` to ``httpx2`` in its package ``__init__``
   and refuses to once ``httpx`` is imported, but the harness imports ``respx`` (and so
   ``httpx``) before Home Assistant. Import Home Assistant first.
2. The harness imports ``_clear_logger_overwrites``, which 2026.11 removed. It is used
   by a helper this repository's tests do not call, so a no-op is enough.
"""

import homeassistant  # noqa: F401  (must come first, see 1.)
import homeassistant.components.logger as _logger

if not hasattr(_logger, "_clear_logger_overwrites"):
    _logger._clear_logger_overwrites = lambda hass: None  # type: ignore[attr-defined]
