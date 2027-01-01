import math
from typing import Dict, Optional, Tuple


DOCK_SNAP_THRESHOLD = 18
DOCK_BREAKAWAY_THRESHOLD = 62
HOVER_GHOST_DELAY_MS = 2000
NOTCH_DODGE_DELAY_MS = 900
INTERACTION_COOLDOWN_SEC = 3.0
POINTER_STILLNESS_PX = 4
GHOST_OPACITY = 0.16
NOTCH_FLARE_PX = 12.0
ELASTIC_STRETCH_MAX_PX = 8.5
ELASTIC_SQUEEZE_MAX_PX = 5.0


def clamp_int(value: int, low: int, high: int) -> int:
    if high < low:
        return low
    if value < low:
        return low
    if value > high:
        return high
    return value


def compute_notch_flare(width: float, height: float, dock_edge: Optional[str], base_flare: float = NOTCH_FLARE_PX) -> float:
    if dock_edge == "top":
        return max(0.0, min(base_flare, width * 0.16, height * 0.45))
    if dock_edge in ("left", "right"):
        return max(0.0, min(base_flare, height * 0.16, width * 0.38))
    return 0.0


def detect_snap_edge(
    card_left: int,
    card_top: int,
    card_right: int,
    card_bottom: int,
    screen_left: int,
    screen_top: int,
    screen_right: int,
    screen_bottom: int,
    snap_px: int = DOCK_SNAP_THRESHOLD,
) -> Optional[str]:
    dist_top = card_top - screen_top
    dist_left = card_left - screen_left
    dist_right = screen_right - card_right

    candidates = []
    if dist_top <= snap_px:
        candidates.append((max(0, dist_top), 0, "top"))
    if dist_left <= snap_px:
        candidates.append((max(0, dist_left), 1, "left"))
    if dist_right <= snap_px:
        candidates.append((max(0, dist_right), 2, "right"))

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][2]


def compute_docked_position(
    edge: str,
    win_w: int,
    win_h: int,
    screen_left: int,
    screen_top: int,
    screen_right: int,
    screen_bottom: int,
    desired_x: int,
    desired_y: int,
) -> Tuple[int, int]:
    max_x = screen_right - win_w
    max_y = screen_bottom - win_h

    if edge == "top":
        return clamp_int(desired_x, screen_left, max_x), screen_top
    if edge == "left":
        return screen_left, clamp_int(desired_y, screen_top, max_y)
    if edge == "right":
        return max(screen_left, max_x), clamp_int(desired_y, screen_top, max_y)
    return clamp_int(desired_x, screen_left, max_x), clamp_int(desired_y, screen_top, max_y)


def compute_pull_tension(
    edge: Optional[str],
    cursor_x: int,
    cursor_y: int,
    screen_left: int,
    screen_top: int,
    screen_right: int,
    screen_bottom: int,
    threshold: int = DOCK_BREAKAWAY_THRESHOLD,
) -> float:
    if edge is None or threshold <= 0:
        return 0.0
    inward = 0
    if edge == "top":
        inward = int(cursor_y) - int(screen_top)
    elif edge == "left":
        inward = int(cursor_x) - int(screen_left)
    elif edge == "right":
        inward = int(screen_right) - int(cursor_x)
    if inward <= 0:
        return 0.0
    ratio = float(inward) / float(threshold)
    if ratio > 1.0:
        return 1.0
    return round(ratio, 3)


def compute_elastic_notch_rect(
    base_left: float,
    base_top: float,
    base_right: float,
    base_bottom: float,
    dock_edge: Optional[str],
    tension: float,
    max_stretch: float = ELASTIC_STRETCH_MAX_PX,
    max_squeeze: float = ELASTIC_SQUEEZE_MAX_PX,
) -> Tuple[float, float, float, float]:
    t = max(0.0, min(1.0, float(tension)))
    if dock_edge is None or t <= 0.001:
        return base_left, base_top, base_right, base_bottom

    eased = 1.0 - math.pow(1.0 - t, 1.65)
    stretch = eased * float(max_stretch)
    w = max(1.0, base_right - base_left)
    h = max(1.0, base_bottom - base_top)

    if dock_edge == "top":
        squeeze = min(eased * float(max_squeeze), w * 0.10)
        return (
            base_left + squeeze,
            base_top,
            base_right - squeeze,
            base_bottom + stretch,
        )
    if dock_edge == "left":
        squeeze = min(eased * float(max_squeeze), h * 0.09)
        return (
            base_left,
            base_top + squeeze,
            base_right + stretch,
            base_bottom - squeeze,
        )
    if dock_edge == "right":
        squeeze = min(eased * float(max_squeeze), h * 0.09)
        return (
            base_left - stretch,
            base_top + squeeze,
            base_right,
            base_bottom - squeeze,
        )
    return base_left, base_top, base_right, base_bottom


def compute_pop_bounce_scale(progress: float) -> Tuple[float, float]:
    t = max(0.0, min(1.0, float(progress)))

    def smoothstep(u: float) -> float:
        return u * u * (3.0 - 2.0 * u)

    if t <= 0.42:
        u = smoothstep(t / 0.42)
        sx = 0.91 + (1.055 - 0.91) * u
        sy = 0.89 + (1.045 - 0.89) * u
        return round(sx, 4), round(sy, 4)
    if t <= 0.76:
        u = smoothstep((t - 0.42) / 0.34)
        sx = 1.055 + (0.988 - 1.055) * u
        sy = 1.045 + (0.992 - 1.045) * u
        return round(sx, 4), round(sy, 4)
    u = smoothstep((t - 0.76) / 0.24)
    sx = 0.988 + (1.0 - 0.988) * u
    sy = 0.992 + (1.0 - 0.992) * u
    return round(sx, 4), round(sy, 4)


def should_undock_from_edge(
    edge: str,
    cursor_x: int,
    cursor_y: int,
    screen_left: int,
    screen_top: int,
    screen_right: int,
    screen_bottom: int,
    threshold: int = DOCK_BREAKAWAY_THRESHOLD,
) -> bool:
    if edge == "top":
        return (cursor_y - screen_top) > threshold
    if edge == "left":
        return (cursor_x - screen_left) > threshold
    if edge == "right":
        return (screen_right - cursor_x) > threshold
    return False


def compute_notch_dodge_target(
    home_edge: str,
    home_x: int,
    home_y: int,
    target_win_w: int,
    target_win_h: int,
    screen_left: int,
    screen_top: int,
    screen_right: int,
    screen_bottom: int,
) -> Tuple[str, int, int]:
    screen_h = max(1, screen_bottom - screen_top)
    if home_edge == "right":
        nx, ny = compute_docked_position(
            "left",
            target_win_w,
            target_win_h,
            screen_left,
            screen_top,
            screen_right,
            screen_bottom,
            screen_left,
            home_y,
        )
        return "left", nx, ny
    if home_edge == "left":
        nx, ny = compute_docked_position(
            "right",
            target_win_w,
            target_win_h,
            screen_left,
            screen_top,
            screen_right,
            screen_bottom,
            screen_right - target_win_w,
            home_y,
        )
        return "right", nx, ny
    mid_y = screen_top + (screen_h - target_win_h) // 2
    nx, ny = compute_docked_position(
        "right",
        target_win_w,
        target_win_h,
        screen_left,
        screen_top,
        screen_right,
        screen_bottom,
        screen_right - target_win_w,
        mid_y,
    )
    return "right", nx, ny


def compute_directional_wave_rect(
    card_left: float,
    card_top: float,
    card_right: float,
    card_bottom: float,
    offset: float,
    dock_edge: Optional[str],
) -> Tuple[float, float, float, float]:
    side_spread = offset * 0.34
    if dock_edge == "top":
        return (
            card_left - side_spread,
            card_top,
            card_right + side_spread,
            card_bottom + offset,
        )
    if dock_edge == "left":
        return (
            card_left,
            card_top - side_spread,
            card_right + offset,
            card_bottom + side_spread,
        )
    if dock_edge == "right":
        return (
            card_left - offset,
            card_top - side_spread,
            card_right,
            card_bottom + side_spread,
        )
    return (
        card_left - offset,
        card_top - offset,
        card_right + offset,
        card_bottom + offset,
    )


def format_taskbar_title(
    value: Optional[int],
    arrow: str,
    stale: bool,
    unit_text: str,
    app_name: str,
) -> str:
    if value is None:
        return app_name
    if stale:
        return f"-- ? {app_name}"
    clean_arrow = arrow.strip()
    if clean_arrow:
        return f"{value} {clean_arrow} {unit_text}"
    return f"{value} {unit_text}"


def has_hidden_event_filters(filters: Dict[str, bool]) -> bool:
    for val in filters.values():
        if not bool(val):
            return True
    return False


class SmartGhostGuard:
    def __init__(
        self,
        dwell_sec: float = HOVER_GHOST_DELAY_MS / 1000.0,
        cooldown_sec: float = INTERACTION_COOLDOWN_SEC,
        jitter_px: int = POINTER_STILLNESS_PX,
    ):
        self.dwell_sec = float(dwell_sec)
        self.cooldown_sec = float(cooldown_sec)
        self.jitter_px = int(jitter_px)
        self._last_interaction_ts: float = -9999.0
        self._last_move_ts: float = -9999.0
        self._anchor_pos: Optional[Tuple[int, int]] = None

    def record_interaction(self, now: float) -> None:
        self._last_interaction_ts = float(now)
        self._last_move_ts = float(now)

    def reset_hover_anchor(self, x: int, y: int, now: float) -> None:
        self._anchor_pos = (int(x), int(y))
        self._last_move_ts = float(now)

    def clear_hover(self) -> None:
        self._anchor_pos = None

    def record_pointer_move(self, x: int, y: int, now: float) -> bool:
        ix = int(x)
        iy = int(y)
        if self._anchor_pos is None:
            self._anchor_pos = (ix, iy)
            self._last_move_ts = float(now)
            return True
        dx = ix - self._anchor_pos[0]
        dy = iy - self._anchor_pos[1]
        if (dx * dx + dy * dy) >= (self.jitter_px * self.jitter_px):
            self._anchor_pos = (ix, iy)
            self._last_move_ts = float(now)
            return True
        return False

    def remaining_delay_ms(self, now: float) -> int:
        since_move = float(now) - self._last_move_ts
        since_inter = float(now) - self._last_interaction_ts
        need_move = max(0.0, self.dwell_sec - since_move)
        need_inter = max(0.0, self.cooldown_sec - since_inter)
        rem = max(need_move, need_inter)
        return int(round(rem * 1000.0))

    def can_activate_ghost(
        self,
        now: float,
        hover_ghost_enabled: bool,
        dock_edge: Optional[str],
        is_compact: bool,
        hovering_control: bool,
        drawer_open: bool,
        menu_open: bool,
        dragging: bool,
        has_input_focus: bool,
    ) -> bool:
        if not hover_ghost_enabled:
            return False
        if dock_edge is not None:
            return False
        if drawer_open or menu_open or dragging or has_input_focus:
            return False
        if not is_compact and hovering_control:
            return False
        if (float(now) - self._last_interaction_ts) < self.cooldown_sec:
            return False
        if (float(now) - self._last_move_ts) < self.dwell_sec:
            return False
        return True


def compute_top_right_anchored_pos(
    old_x: int,
    old_y: int,
    old_w: int,
    new_w: int,
    new_h: int,
    screen_left: int,
    screen_top: int,
    screen_right: int,
    screen_bottom: int,
) -> Tuple[int, int]:
    desired_x = int(old_x) + int(old_w) - int(new_w)
    desired_y = int(old_y)
    clamped_x = clamp_int(desired_x, screen_left, screen_right - new_w)
    clamped_y = clamp_int(desired_y, screen_top, screen_bottom - new_h)
    return clamped_x, clamped_y
