try:
    from enum import StrEnum
except ImportError:
    from enum import StrEnum  # type: ignore[reportMissingImports]

try:
    from typing import TypeAlias
except ImportError:
    from typing import TypeAlias  # type: ignore[reportMissingImports]

__all__ = ["StrEnum", "TypeAlias"]
