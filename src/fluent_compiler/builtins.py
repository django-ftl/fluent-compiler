from collections.abc import Callable

from .types import fluent_date, fluent_number

NUMBER = fluent_number
DATETIME = fluent_date


BUILTINS: dict[str, Callable] = {
    "NUMBER": NUMBER,
    "DATETIME": DATETIME,
}
