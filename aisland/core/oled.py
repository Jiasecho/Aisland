"""Per-display OLED preferences and a clock-driven protection policy (no Qt)."""
from dataclasses import asdict, dataclass
import math


@dataclass(frozen=True)
class OledOptions:
    enabled: bool = True
    pixel_shift: bool = True
    idle_dim: bool = True
    auto_hide: bool = False
    shift_interval_s: float = 180.0
    shift_range_px: int = 8
    dim_after_s: float = 90.0
    hide_after_s: float = 600.0
    dim_amount: float = 0.45


OLED_DEFAULTS = {**asdict(OledOptions()), "screens": {}}
OLED_SWITCHES = ("enabled", "pixel_shift", "idle_dim", "auto_hide")


def options_for(raw, screen_key: str) -> OledOptions:
    """Screen names are literal map keys, including dots in Windows names."""
    values = dict(raw) if isinstance(raw, dict) else {}
    screens = values.pop("screens", {})
    override = screens.get(screen_key) if isinstance(screens, dict) else None
    if isinstance(override, dict):
        values.update(override)
    defaults = OledOptions()

    def number(key, low, high):
        try:
            value = float(values.get(key, getattr(defaults, key)))
            if not math.isfinite(value):
                raise ValueError
            return max(low, min(high, value))
        except (TypeError, ValueError, OverflowError):
            return getattr(defaults, key)

    switches = {key: values[key] if isinstance(values.get(key), bool) else getattr(defaults, key)
                for key in OLED_SWITCHES}
    return OledOptions(**switches,
                       shift_interval_s=number("shift_interval_s", 30, 3600),
                       shift_range_px=round(number("shift_range_px", 1, 32)),
                       dim_after_s=number("dim_after_s", 10, 3600),
                       hide_after_s=number("hide_after_s", 60, 86400),
                       dim_amount=number("dim_amount", 0.1, 0.75))


class OledProtection:
    def __init__(self, options: OledOptions, now: float):
        self.options = options
        self.offset_px = 0
        self._direction = 1
        self.last_interaction = now
        self.next_shift = now + options.shift_interval_s
        self.dimmed = self.hidden = False

    def configure(self, options: OledOptions, now: float) -> bool:
        if options == self.options:
            return False
        self.options = options
        if not options.enabled or not options.pixel_shift:
            self.offset_px = 0
        self.offset_px = max(-options.shift_range_px, min(options.shift_range_px, self.offset_px))
        self.next_shift = now + options.shift_interval_s
        self.touch(now)
        return True

    def touch(self, now: float):
        self.last_interaction = now
        self.dimmed = self.hidden = False

    def reset_shift(self, now: float):
        self.offset_px = 0
        self._direction = 1
        self.next_shift = now + self.options.shift_interval_s

    def step(self, now: float, *, interacting=False, suspend_shift=False, keep_visible=False):
        opts = self.options
        if not opts.enabled:
            self.offset_px = 0
            self.touch(now)
            return
        if interacting:
            self.touch(now)
        idle = max(0.0, now - self.last_interaction)
        self.dimmed = opts.idle_dim and idle >= opts.dim_after_s
        self.hidden = opts.auto_hide and not keep_visible and idle >= opts.hide_after_s
        if suspend_shift or self.hidden or not opts.pixel_shift:
            self.next_shift = now + opts.shift_interval_s
        elif now >= self.next_shift:
            # Advance only once after suspend/resume; never catch up in a burst.
            limit = opts.shift_range_px
            if self.offset_px >= limit:
                self._direction = -1
            elif self.offset_px <= -limit:
                self._direction = 1
            self.offset_px = max(-limit, min(limit, self.offset_px + self._direction * min(2, limit)))
            self.next_shift = now + opts.shift_interval_s
