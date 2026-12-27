from typing import Optional, Tuple


DOCK_SNAP_THRESHOLD = 18
DOCK_BREAKAWAY_THRESHOLD = 62
HOVER_GHOST_DELAY_MS = 1000
NOTCH_DODGE_DELAY_MS = 850
GHOST_OPACITY = 0.16


def clamp_int(value: int, low: int, high: int) -> int:
    if high < low:
        return low
    if value < low:
        return low
    if value > high:
        return high
    return value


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
    side_spread = offset * 0.42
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
