from __future__ import annotations

import warnings
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal, Self, TypeAlias, get_args, overload

import pytz
from babel.core import Locale
from babel.dates import format_date, format_time, get_datetime_format, get_timezone
from babel.numbers import NumberPattern, get_currency_name, get_currency_unit_pattern, parse_pattern


class FormatStyle(StrEnum):
    DECIMAL = "decimal"
    CURRENCY = "currency"
    PERCENT = "percent"


class CurrencyDisplay(StrEnum):
    SYMBOL = "symbol"
    CODE = "code"
    NAME = "name"


DateStyle: TypeAlias = (
    Literal[
        "full",
        "long",
        "medium",
        "short",
    ]
    | None
)

TimeStyle: TypeAlias = (
    Literal[
        "full",
        "long",
        "medium",
        "short",
    ]
    | None
)


# Backwards compat constants in case anyone is importing these
FORMAT_STYLE_DECIMAL = FormatStyle.DECIMAL
FORMAT_STYLE_CURRENCY = FormatStyle.CURRENCY
FORMAT_STYLE_PERCENT = FormatStyle.PERCENT
FORMAT_STYLE_OPTIONS: set[FormatStyle] = set(FormatStyle)

CURRENCY_DISPLAY_SYMBOL = CurrencyDisplay.SYMBOL
CURRENCY_DISPLAY_CODE = CurrencyDisplay.CODE
CURRENCY_DISPLAY_NAME = CurrencyDisplay.NAME
CURRENCY_DISPLAY_OPTIONS: set[CurrencyDisplay] = set(CurrencyDisplay)

DATE_STYLE_OPTIONS: set[str | None] = set(get_args(get_args(DateStyle)[0])) | {None}
TIME_STYLE_OPTIONS: set[str | None] = set(get_args(get_args(TimeStyle)[0])) | {None}


class FluentType:
    def format(self, locale):
        raise NotImplementedError()


class FluentNone(FluentType):
    def __init__(self, name: str | None = None):
        self.name = name

    def __eq__(self, other: object) -> bool:
        return isinstance(other, FluentNone) and self.name == other.name

    def format(self, locale: Locale) -> str:
        return self.name or "???"

    def __repr__(self):
        return f"<FluentNone({self.name!r})>"


@dataclass
class NumberFormatOptions:
    # We follow the Intl.NumberFormat parameter names here,
    # rather than using underscores as per PEP8, so that
    # we can stick to Fluent spec more easily.

    # Keyword args available to FTL authors must be synced to fluent_number.ftl_arg_spec below

    # See https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/NumberFormat
    style: FormatStyle = FormatStyle.DECIMAL
    currency: str | None = None
    currencyDisplay: CurrencyDisplay = CurrencyDisplay.SYMBOL
    useGrouping: bool = True
    minimumIntegerDigits: int | None = None
    minimumFractionDigits: int | None = None
    maximumFractionDigits: int | None = None
    minimumSignificantDigits: int | None = None
    maximumSignificantDigits: int | None = None

    def __post_init__(self):
        self.currencyDisplay = CurrencyDisplay(self.currencyDisplay)
        self.style = FormatStyle(self.style)


class FluentNumber(FluentType):
    default_number_format_options = NumberFormatOptions()

    def __new__(cls, value: Decimal | float | FluentFloat, **kwargs) -> Self:
        self = super().__new__(cls, value)
        return self._init(value, kwargs)

    def _init(self, value: Decimal | float | FluentNumber, kwargs: dict[str, int | str | bool]) -> FluentNumber:
        self.options = merge_options(
            NumberFormatOptions,
            getattr(value, "options", self.default_number_format_options),
            kwargs,
        )

        if self.options.style == FORMAT_STYLE_CURRENCY and self.options.currency is None:
            raise ValueError("currency must be provided")

        return self

    def format(self, locale: Locale) -> str:
        if self.options.style == FORMAT_STYLE_DECIMAL:
            base_pattern = locale.decimal_formats.get(None)
            pattern = self._apply_options(base_pattern)
            return pattern.apply(self, locale)
        elif self.options.style == FORMAT_STYLE_PERCENT:
            base_pattern = locale.percent_formats.get(None)
            pattern = self._apply_options(base_pattern)
            return pattern.apply(self, locale)
        elif self.options.style == FORMAT_STYLE_CURRENCY:
            if self.options.currencyDisplay == CurrencyDisplay.NAME:
                return self._format_currency_long_name(locale)
            else:
                base_pattern = locale.currency_formats["standard"]
                pattern = self._apply_options(base_pattern)
                return pattern.apply(self, locale, currency=self.options.currency, currency_digits=False)

    def _apply_options(self, pattern: NumberPattern) -> NumberPattern:
        # We are essentially trying to copy the
        # https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/NumberFormat
        # API using Babel number formatting routines, which is slightly awkward
        # but not too bad as they are both based on Unicode standards.

        # The easiest route is to start from the existing NumberPattern, and
        # then change its attributes so that Babel's number formatting routines
        # do the right thing. The NumberPattern.pattern string then becomes
        # incorrect, but it is not used when formatting, it is only used
        # initially to set the other attributes.
        pattern = clone_pattern(pattern)
        if not self.options.useGrouping:
            pattern.grouping = _UNGROUPED_PATTERN.grouping
        if self.options.style == FORMAT_STYLE_CURRENCY and self.options.currencyDisplay == CURRENCY_DISPLAY_CODE:
            # Not sure of the correct algorithm here, but this seems to
            # work:
            def replacer(s):
                return s.replace("¤", "¤¤")

            pattern.suffix = (replacer(pattern.suffix[0]), replacer(pattern.suffix[1]))
            pattern.prefix = (replacer(pattern.prefix[0]), replacer(pattern.prefix[1]))
        if self.options.minimumSignificantDigits is not None or self.options.maximumSignificantDigits is not None:
            # This triggers babel routines into 'significant digits' mode:
            pattern.pattern = "@"
            # We then manually set int_prec, and leave the rest as they are.
            min_digits = 1 if self.options.minimumSignificantDigits is None else self.options.minimumSignificantDigits
            max_digits = (
                min_digits if self.options.maximumSignificantDigits is None else self.options.maximumSignificantDigits
            )
            pattern.int_prec = (min_digits, max_digits)
        else:
            if self.options.minimumIntegerDigits is not None:
                pattern.int_prec = (
                    self.options.minimumIntegerDigits,
                    pattern.int_prec[1],
                )
            if self.options.minimumFractionDigits is not None:
                pattern.frac_prec = (
                    self.options.minimumFractionDigits,
                    pattern.frac_prec[1],
                )
            if self.options.maximumFractionDigits is not None:
                pattern.frac_prec = (
                    pattern.frac_prec[0],
                    self.options.maximumFractionDigits,
                )

        return pattern

    def _format_currency_long_name(self, locale: Locale) -> str:
        # This reproduces some of bable.numbers._format_currency_long_name
        # Step 3.
        unit_pattern = get_currency_unit_pattern(self.options.currency, count=self, locale=locale)

        # Step 4.
        display_name = get_currency_name(self.options.currency, count=self, locale=locale)

        # Step 5.
        base_pattern = locale.decimal_formats.get(None)
        pattern = self._apply_options(base_pattern)

        number_part = pattern.apply(
            self,
            locale,
            currency=self.options.currency,
        )
        return unit_pattern.format(number_part, display_name)


@overload
def merge_options(
    options_class: type[DateFormatOptions],
    base: DateFormatOptions | None,
    kwargs: dict[str, int | str | bool],
) -> DateFormatOptions: ...


@overload
def merge_options(
    options_class: type[NumberFormatOptions],
    base: NumberFormatOptions | None,
    kwargs: dict[str, int | str | bool],
) -> NumberFormatOptions: ...


def merge_options(
    options_class: type[DateFormatOptions | NumberFormatOptions],
    base: DateFormatOptions | NumberFormatOptions | None,
    kwargs: dict[str, int | str | bool],
) -> DateFormatOptions | NumberFormatOptions:
    """
    Given an 'options_class', an optional 'base' object to copy from,
    and some keyword arguments, create a new options instance
    """
    if base is not None and not kwargs:
        # We can safely re-use base, because we don't
        # mutate options objects outside this function.
        return base

    retval = options_class()

    if base is not None:
        # We only copy values in `__dict__` to avoid class attributes.
        retval.__dict__.update(base.__dict__)

    # Use the options_class constructor because it might
    # have validators defined for the fields.
    kwarg_options = options_class(**kwargs)  # type: ignore[reportArgumenType]
    # Then merge, using only the ones explicitly given as keyword params.
    for k in kwargs:
        setattr(retval, k, getattr(kwarg_options, k))

    return retval


# We want types that inherit from both FluentNumber and a native type,
# so that:
#
# 1) developers can just pass native types if they don't want to specify
#    options, and fluent should handle these the same internally.
#
# 2) if they are using functions in messages, these can be passed FluentNumber
#    instances in place of a native type and will work just the same without
#    modification (in most cases).


class FluentInt(FluentNumber, int):
    pass


class FluentFloat(FluentNumber, float):
    pass


class FluentDecimal(FluentNumber, Decimal):
    pass


def fluent_number(number: Any, **kwargs) -> FluentNone | FluentNumber:
    if isinstance(number, FluentNumber) and not kwargs:
        return number
    if isinstance(number, int):
        return FluentInt(number, **kwargs)
    elif isinstance(number, float):
        return FluentFloat(number, **kwargs)
    elif isinstance(number, Decimal):
        return FluentDecimal(number, **kwargs)
    elif isinstance(number, FluentNone):
        return number
    else:
        raise TypeError(f"Can't use fluent_number with object {number} of type {type(number)}")


# Specify arg spec manually, for three reasons:
# 1. To avoid having to specify kwargs explicitly, which results
#    in duplication, and in unnecessary work inside FluentNumber
# 2. To stop 'style' and 'currency' being used inside FTL files
# 3. To avoid needing inspection to do this work.
fluent_number.ftl_arg_spec = (
    1,
    [
        "currencyDisplay",
        "useGrouping",
        "minimumIntegerDigits",
        "minimumFractionDigits",
        "maximumFractionDigits",
        "minimumSignificantDigits",
        "maximumSignificantDigits",
    ],
)


_UNGROUPED_PATTERN = parse_pattern("#0")


def clone_pattern(pattern: NumberPattern) -> NumberPattern:
    return NumberPattern(
        pattern.pattern,
        pattern.prefix,
        pattern.suffix,
        pattern.grouping,
        pattern.int_prec,
        pattern.frac_prec,
        pattern.exp_prec,
        pattern.exp_plus,
    )


@dataclass
class DateFormatOptions:
    # Parameters.
    # See https://projectfluent.org/fluent/guide/functions.html#datetime

    # Developer only
    timeZone: tzinfo | None = None

    # Other
    # Keyword args available to FTL authors must be synced to fluent_date.ftl_arg_spec below

    hour12: bool | None = None
    weekday: str | None = None
    era: str | None = None
    year: str | None = None
    month: str | None = None
    day: str | None = None
    hour: str | None = None
    minute: str | None = None
    second: str | None = None
    timeZoneName: str | None = None

    # See https://github.com/tc39/proposal-ecma402-datetime-style
    dateStyle: DateStyle | None = None
    timeStyle: TimeStyle | None = None

    def __post_init__(self):
        if self.dateStyle not in DATE_STYLE_OPTIONS:
            raise ValueError(f"{self.dateStyle} is not a valid option for dateStyle, choose from: {DATE_STYLE_OPTIONS}")
        if self.timeStyle not in TIME_STYLE_OPTIONS:
            raise ValueError(f"{self.timeStyle} is not a valid option for dateStyle, choose from: {TIME_STYLE_OPTIONS}")


_SUPPORTED_DATETIME_OPTIONS = ["dateStyle", "timeStyle", "timeZone"]


class FluentDateType(FluentType):
    # We need to match signature of `__init__` and `__new__` due to the way
    # some Python implementation (e.g. PyPy) implement some methods.
    # So we leave those alone, and implement another `_init_options`
    # which is called from other constructors.
    def _init_options(self, dt_obj: date | datetime | FluentDate, kwargs: dict[str, str | bool]):
        if "timeStyle" in kwargs and not isinstance(self, datetime):
            raise TypeError("timeStyle option can only be specified for datetime instances, not date instance")

        self.options = merge_options(DateFormatOptions, getattr(dt_obj, "options", None), kwargs)
        for k in kwargs:
            if k not in _SUPPORTED_DATETIME_OPTIONS:
                warnings.warn(f"FluentDateType option {k} is not yet supported")

    def format(self, locale: Locale) -> str:
        if isinstance(self, datetime):
            selftz = _ensure_datetime_tzinfo(self, tzinfo_obj=self.options.timeZone)
        else:
            selftz = self

        if self.options.dateStyle is None and self.options.timeStyle is None:
            return format_date(selftz, format="medium", locale=locale)
        elif self.options.dateStyle is None and self.options.timeStyle is not None:
            return format_time(selftz, format=self.options.timeStyle, locale=locale)
        elif self.options.dateStyle is not None and self.options.timeStyle is None:
            return format_date(selftz, format=self.options.dateStyle, locale=locale)
        else:
            # Both date and time. Logic copied from babel.dates.format_datetime,
            # with modifications.
            # Which datetime format do we pick? We arbitrarily pick dateStyle.

            return (
                get_datetime_format(self.options.dateStyle, locale=locale)
                .replace("'", "")
                .replace(
                    "{0}",
                    format_time(selftz, self.options.timeStyle, tzinfo=None, locale=locale),
                )
                .replace("{1}", format_date(selftz, self.options.dateStyle, locale=locale))
            )


def _ensure_datetime_tzinfo(dt: FluentDateTime, tzinfo_obj: tzinfo | None = None) -> FluentDateTime:
    """
    Ensure the datetime passed has an attached tzinfo.
    """
    # Adapted from babel's function.
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=pytz.UTC)
    if tzinfo_obj is not None:
        dt = dt.astimezone(get_timezone(tzinfo_obj))
        if hasattr(tzinfo_obj, "normalize"):  # pytz
            dt = tzinfo_obj.normalize(datetime)
    return dt


class FluentDate(FluentDateType, date):
    @classmethod
    def from_date(cls, dt_obj: date | FluentDate, **kwargs) -> FluentDate:
        obj = cls(dt_obj.year, dt_obj.month, dt_obj.day)
        obj._init_options(dt_obj, kwargs)
        return obj


class FluentDateTime(FluentDateType, datetime):
    @classmethod
    def from_date_time(cls, dt_obj: datetime, **kwargs) -> FluentDateTime:
        obj = cls(
            dt_obj.year,
            dt_obj.month,
            dt_obj.day,
            dt_obj.hour,
            dt_obj.minute,
            dt_obj.second,
            dt_obj.microsecond,
            tzinfo=dt_obj.tzinfo,
        )
        obj._init_options(dt_obj, kwargs)
        return obj


def fluent_date(dt: date | datetime | FluentDateType, **kwargs) -> FluentDateType:
    if isinstance(dt, FluentDateType) and not kwargs:
        return dt
    if isinstance(dt, datetime):
        return FluentDateTime.from_date_time(dt, **kwargs)
    elif isinstance(dt, date):
        return FluentDate.from_date(dt, **kwargs)
    elif isinstance(dt, FluentNone):
        return dt
    else:
        raise TypeError(f"Can't use fluent_date with object {dt} of type {type(dt)}")


fluent_date.ftl_arg_spec = (
    1,
    [
        "hour12",
        "weekday",
        "era",
        "year",
        "month",
        "day",
        "hour",
        "minute",
        "second",
        "timeZoneName",
        "dateStyle",
        "timeStyle",
    ],
)
