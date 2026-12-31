"""prettytwig: an opinionated, fully configurable Twig formatter."""

from __future__ import annotations

from prettytwig.config import settings_for
from prettytwig.formatter import FormatResult, FormattingError, format_details, format_source
from prettytwig.lint import LintDiagnostic, lint_source
from prettytwig.parsing import TwigSyntaxError
from prettytwig.settings import PRESETS, Settings, SettingsError

__version__ = "1.0.1"

__all__ = [
    "PRESETS",
    "FormatResult",
    "FormattingError",
    "LintDiagnostic",
    "Settings",
    "SettingsError",
    "TwigSyntaxError",
    "__version__",
    "format_details",
    "format_source",
    "lint_source",
    "settings_for",
]
