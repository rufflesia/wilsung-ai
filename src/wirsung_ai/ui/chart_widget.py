import math
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from wirsung_ai.analytics import aggregate_bar_buckets
from wirsung_ai.i18n import I18nManager


CHART_MODES = ["line_dots", "smooth_area", "dots_only", "step_bars"]
MAX_CHART_WAVES = 4

EVENT_COLORS = {
    "carb": QColor("#FDBA12"),
    "insulin": QColor("#38BDF8"),
    "exercise": QColor("#C084FC"),
    "health": QColor("#FB7185"),
    "bgm": QColor("#F8FAFC"),
}


def is_glucose_normal(value: Optional[int]) -> bool:
    if value is None:
        return True
    if 70 <= value <= 180:
        return True
    return False


def get_glucose_color(value: Optional[int], stale: bool = False) -> QColor:
    if stale or value is None:
        return QColor("#7D91AD")
    if 70 <= value <= 180:
        return QColor("#FDBA12")
    return QColor("#FF453A")


def get_wave_color(value: Optional[int]) -> QColor:
    if value is None:
        return QColor("#FDBA12")
    if 70 <= value <= 180:
        return QColor("#FDBA12")
    return QColor("#FF453A")


def _top_rounded_rect_path(rect: QRectF, radius: float) -> QPainterPath:
    r = min(radius, rect.width() / 2.0, rect.height())
    x0 = rect.left()
    y0 = rect.top()
    x1 = rect.right()
    y1 = rect.bottom()
    path = QPainterPath()
    path.moveTo(x0, y1)
    path.lineTo(x0, y0 + r)
    if r > 0.0:
        path.arcTo(QRectF(x0, y0, 2.0 * r, 2.0 * r), 180.0, -90.0)
    path.lineTo(x1 - r, y0)
    if r > 0.0:
        path.arcTo(QRectF(x1 - 2.0 * r, y0, 2.0 * r, 2.0 * r), 90.0, -90.0)
    path.lineTo(x1, y1)
    path.closeSubpath()
    return path


class GlucoseChartWidget(QWidget):
    def __init__(self, i18n: I18nManager, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.i18n = i18n
        self.setMinimumHeight(138)
        self.setMouseTracking(True)

        self._readings: List[Dict[str, Any]] = []
        self._events: List[Dict[str, Any]] = []
        self._hours: int = 3
        self._chart_mode: str = "line_dots"
        self._filters: Dict[str, bool] = {
            "carb": True,
            "insulin": True,
            "exercise": True,
            "health": True,
            "bgm": True,
            "source_api": True,
            "source_ui": True,
        }

        self._points: List[Tuple[QPointF, Dict[str, Any]]] = []
        self._bar_items: List[Tuple[QRectF, QPointF, Dict[str, Any]]] = []
        self._event_markers: List[Tuple[QPointF, Dict[str, Any]]] = []
        self._hovered_point: Optional[Tuple[QPointF, Dict[str, Any]]] = None
        self._hovered_bar: Optional[Tuple[QRectF, QPointF, Dict[str, Any]]] = None
        self._hovered_event: Optional[Tuple[QPointF, Dict[str, Any]]] = None
        self._last_plot_rect: QRectF = QRectF()

        self._data_revision: int = 0
        self._static_cache: Optional[QPixmap] = None
        self._static_cache_key: Optional[Tuple[Any, ...]] = None

        self._waves: List[Dict[str, Any]] = []
        self._wave_timer = QTimer(self)
        self._wave_timer.setInterval(33)
        self._wave_timer.timeout.connect(self._tick_waves)

    def _invalidate_cache(self) -> None:
        self._data_revision += 1
        self._static_cache = None
        self._static_cache_key = None

    def invalidate_language_cache(self) -> None:
        self._invalidate_cache()
        self.update()

    def set_data(
        self,
        readings_24h: List[Dict[str, Any]],
        events_24h: List[Dict[str, Any]],
        hours: int,
    ) -> None:
        self._hours = hours
        now_ts = int(time.time())
        cutoff = now_ts - hours * 3600

        filtered_readings: List[Dict[str, Any]] = []
        for r in readings_24h:
            if int(r.get("epoch", 0)) >= cutoff:
                filtered_readings.append(r)
        self._readings = filtered_readings

        filtered_events: List[Dict[str, Any]] = []
        for ev in events_24h:
            ep = int(ev.get("event_epoch", 0))
            if ep >= cutoff and ep <= now_ts + 300:
                filtered_events.append(ev)
        self._events = filtered_events

        self._hovered_point = None
        self._hovered_bar = None
        self._hovered_event = None
        self._invalidate_cache()
        self.update()

    def set_chart_mode(self, mode: str) -> None:
        if mode in CHART_MODES and mode != self._chart_mode:
            self._chart_mode = mode
            self._hovered_point = None
            self._hovered_bar = None
            self._invalidate_cache()
            self.update()

    def set_filters(self, filters: Dict[str, bool]) -> None:
        self._filters = dict(filters)
        self._invalidate_cache()
        self.update()

    def trigger_wave(self, glucose_value: Optional[int]) -> None:
        color = get_wave_color(glucose_value)
        now = time.monotonic()
        for idx in range(2):
            self._waves.append(
                {
                    "start": now + idx * 0.20,
                    "duration": 0.85,
                    "color": color,
                }
            )
        if len(self._waves) > MAX_CHART_WAVES:
            self._waves = self._waves[-MAX_CHART_WAVES:]
        if not self._wave_timer.isActive():
            self._wave_timer.start()
        self.update()

    def _tick_waves(self) -> None:
        now = time.monotonic()
        alive: List[Dict[str, Any]] = []
        for w in self._waves:
            if now < w["start"] + w["duration"]:
                alive.append(w)
        self._waves = alive
        if not self._waves:
            self._wave_timer.stop()
        self.update()

    def _dot_radius_for_hours(self) -> float:
        if self._hours <= 1:
            return 3.3
        if self._hours <= 3:
            return 2.6
        if self._hours <= 6:
            return 2.1
        if self._hours <= 12:
            return 1.5
        return 1.2

    def _event_is_visible(self, ev: Dict[str, Any]) -> bool:
        ev_type = str(ev.get("event_type", "health")).lower()
        if not self._filters.get(ev_type, True):
            return False
        src = str(ev.get("source", "manual")).lower()
        if src in ("dexcom_v3", "clarity_csv"):
            if not self._filters.get("source_api", True):
                return False
        else:
            if not self._filters.get("source_ui", True):
                return False
        return True

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()

        best_ev: Optional[Tuple[QPointF, Dict[str, Any]]] = None
        best_ev_dist = 14.0 * 14.0
        for pt, ev in self._event_markers:
            dx = pt.x() - pos.x()
            dy = pt.y() - pos.y()
            d2 = dx * dx + dy * dy
            if d2 < best_ev_dist:
                best_ev_dist = d2
                best_ev = (pt, ev)

        best_bar: Optional[Tuple[QRectF, QPointF, Dict[str, Any]]] = None
        best_pt: Optional[Tuple[QPointF, Dict[str, Any]]] = None

        if best_ev is None:
            if self._chart_mode == "step_bars":
                best_dx = 16.0
                for rect_b, top_pt, bucket in self._bar_items:
                    hit_rect = rect_b.adjusted(-3.0, -14.0, 3.0, 4.0)
                    if hit_rect.contains(pos):
                        dx = abs(top_pt.x() - pos.x())
                        if dx < best_dx:
                            best_dx = dx
                            best_bar = (rect_b, top_pt, bucket)
            else:
                best_pt_dist = 18.0 * 18.0
                for pt, reading in self._points:
                    dx = pt.x() - pos.x()
                    dy = pt.y() - pos.y()
                    d2 = dx * dx + dy * dy
                    if d2 < best_pt_dist:
                        best_pt_dist = d2
                        best_pt = (pt, reading)

        if (
            best_ev != self._hovered_event
            or best_pt != self._hovered_point
            or best_bar != self._hovered_bar
        ):
            self._hovered_event = best_ev
            self._hovered_point = best_pt
            self._hovered_bar = best_bar
            self.update()

    def leaveEvent(self, event) -> None:
        if (
            self._hovered_point is not None
            or self._hovered_event is not None
            or self._hovered_bar is not None
        ):
            self._hovered_point = None
            self._hovered_bar = None
            self._hovered_event = None
            self.update()
        super().leaveEvent(event)

    def _build_smooth_path(self, seg: List[Tuple[QPointF, Dict[str, Any]]], plot: QRectF) -> QPainterPath:
        path = QPainterPath(seg[0][0])
        if len(seg) == 2:
            path.lineTo(seg[1][0])
            return path
        min_py = plot.top() + 2.0
        max_py = plot.bottom() - 2.0
        for i in range(len(seg) - 1):
            p0 = seg[i][0]
            if i > 0:
                p_prev = seg[i - 1][0]
            else:
                p_prev = p0
            p1 = seg[i + 1][0]
            if i + 2 < len(seg):
                p_next = seg[i + 2][0]
            else:
                p_next = p1
            lo_y = max(min_py, min(p0.y(), p1.y()) - 4.0)
            hi_y = min(max_py, max(p0.y(), p1.y()) + 4.0)
            c1_x = p0.x() + (p1.x() - p_prev.x()) / 6.0
            c1_y = max(lo_y, min(hi_y, p0.y() + (p1.y() - p_prev.y()) / 6.0))
            c2_x = p1.x() - (p_next.x() - p0.x()) / 6.0
            c2_y = max(lo_y, min(hi_y, p1.y() - (p_next.y() - p0.y()) / 6.0))
            path.cubicTo(QPointF(c1_x, c1_y), QPointF(c2_x, c2_y), p1)
        return path

    def _draw_event_shape(
        self,
        painter: QPainter,
        pt: QPointF,
        ev: Dict[str, Any],
        highlighted: bool,
    ) -> None:
        ev_type = str(ev.get("event_type", "health")).lower()
        src = str(ev.get("source", "manual")).lower()
        status = str(ev.get("status", "CONFIRMED")).upper()
        color = EVENT_COLORS.get(ev_type, QColor("#F8FAFC"))

        r = 5.0
        if self._hours >= 12:
            r = 4.0
        if highlighted:
            r += 1.6

        if src in ("dexcom_v3", "clarity_csv"):
            ring_pen = QPen(QColor(248, 250, 252, 220), 1.4)
            painter.setPen(ring_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pt, r + 2.4, r + 2.4)
        elif status in ("PLANNED", "AWAITING_CONFIRMATION"):
            dash_pen = QPen(color, 1.2, Qt.PenStyle.DashLine)
            painter.setPen(dash_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(pt, r + 2.6, r + 2.6)

        painter.setPen(QPen(QColor(11, 23, 42, 230), 1.1))
        painter.setBrush(color)

        if ev_type == "carb":
            diamond = QPolygonF(
                [
                    QPointF(pt.x(), pt.y() - r),
                    QPointF(pt.x() + r, pt.y()),
                    QPointF(pt.x(), pt.y() + r),
                    QPointF(pt.x() - r, pt.y()),
                ]
            )
            painter.drawPolygon(diamond)
        elif ev_type == "insulin":
            tri = QPolygonF(
                [
                    QPointF(pt.x() - r, pt.y() - r * 0.75),
                    QPointF(pt.x() + r, pt.y() - r * 0.75),
                    QPointF(pt.x(), pt.y() + r * 1.05),
                ]
            )
            painter.drawPolygon(tri)
        elif ev_type == "exercise":
            sq = QRectF(pt.x() - r * 0.85, pt.y() - r * 0.85, r * 1.7, r * 1.7)
            painter.drawRoundedRect(sq, 2.2, 2.2)
        elif ev_type == "health":
            cross_pen = QPen(color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(cross_pen)
            painter.drawLine(QPointF(pt.x() - r * 0.8, pt.y()), QPointF(pt.x() + r * 0.8, pt.y()))
            painter.drawLine(QPointF(pt.x(), pt.y() - r * 0.8), QPointF(pt.x(), pt.y() + r * 0.8))
        else:
            painter.setPen(QPen(QColor("#F8FAFC"), 1.6))
            painter.setBrush(QColor(11, 23, 42, 230))
            painter.drawEllipse(pt, r * 0.85, r * 0.85)

    def _format_event_tooltip(self, ev: Dict[str, Any]) -> str:
        ev_type = str(ev.get("event_type", "health")).lower()
        val = float(ev.get("value", 0.0))
        sub = str(ev.get("subtype", "")).lower()
        src = str(ev.get("source", "manual")).lower()
        t_str = datetime.fromtimestamp(int(ev["event_epoch"])).strftime("%H:%M")

        if ev_type == "carb":
            label = f"{self.i18n.t('filter_carbs')} {val:g}g"
        elif ev_type == "insulin":
            label = f"{self.i18n.t('filter_insulin')} {val:g}U"
        elif ev_type == "exercise":
            label = f"{self.i18n.t('filter_exercise')} {val:g}m"
        elif ev_type == "bgm":
            label = f"{self.i18n.t('filter_bgm')} {val:g}"
        else:
            if sub == "sleep" and val > 0:
                label = f"{self.i18n.t('sub_sleep')} {val:g}h"
            else:
                label = self.i18n.t("filter_health")

        if src in ("dexcom_v3", "clarity_csv"):
            src_tag = "API"
        else:
            src_tag = "UI"
        return f"{label} · {src_tag} · {t_str}"

    def _ensure_static_cache(self) -> QPixmap:
        w = max(1, self.width())
        h = max(1, self.height())
        dpr = max(1.0, float(self.devicePixelRatioF()))
        cache_key = (w, h, round(dpr, 2), self._data_revision, self.i18n.language)
        if self._static_cache is not None and self._static_cache_key == cache_key:
            return self._static_cache

        phys_w = max(1, int(round(w * dpr)))
        phys_h = max(1, int(round(h * dpr)))
        pix = QPixmap(phys_w, phys_h)
        pix.setDevicePixelRatio(dpr)
        pix.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self._render_static_layer(painter, QRectF(0.0, 0.0, float(w), float(h)))
        painter.end()

        self._static_cache = pix
        self._static_cache_key = cache_key
        return pix

    def _render_static_layer(self, painter: QPainter, rect: QRectF) -> None:
        pad_l = 32.0
        pad_r = 12.0
        pad_t = 14.0
        pad_b = 22.0
        plot = QRectF(
            rect.left() + pad_l,
            rect.top() + pad_t,
            max(10.0, rect.width() - pad_l - pad_r),
            max(10.0, rect.height() - pad_t - pad_b),
        )
        self._last_plot_rect = plot

        bg_path = QPainterPath()
        bg_path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 14.0, 14.0)
        bg_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        bg_grad.setColorAt(0.0, QColor(9, 20, 38, 224))
        bg_grad.setColorAt(1.0, QColor(6, 14, 28, 232))
        painter.fillPath(bg_path, bg_grad)

        border_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        border_grad.setColorAt(0.0, QColor(253, 186, 18, 42))
        border_grad.setColorAt(1.0, QColor(148, 163, 184, 22))
        painter.setPen(QPen(border_grad, 1.0))
        painter.drawPath(bg_path)

        values: List[int] = []
        for r in self._readings:
            if "value" in r:
                values.append(int(r["value"]))

        if values:
            min_y = min(55, min(values) - 15)
            max_y = max(210, max(values) + 20)
        else:
            min_y = 55
            max_y = 210
        span_y = max(1.0, float(max_y - min_y))

        def map_y(val: float) -> float:
            ratio = (val - min_y) / span_y
            return plot.bottom() - ratio * plot.height()

        y_180 = map_y(180)
        y_125 = map_y(125)
        y_70 = map_y(70)

        painter.save()
        plot_clip = QPainterPath()
        plot_clip.addRoundedRect(plot, 6.0, 6.0)
        painter.setClipPath(plot_clip)

        band_rect = QRectF(plot.left(), y_180, plot.width(), max(1.0, y_70 - y_180))
        band_grad = QLinearGradient(0, y_180, 0, y_70)
        band_grad.setColorAt(0.0, QColor(253, 186, 18, 26))
        band_grad.setColorAt(0.5, QColor(253, 186, 18, 14))
        band_grad.setColorAt(1.0, QColor(253, 186, 18, 26))
        painter.fillRect(band_rect, band_grad)

        low_band = QRectF(plot.left(), y_70, plot.width(), max(1.0, plot.bottom() - y_70))
        low_grad = QLinearGradient(0, y_70, 0, plot.bottom())
        low_grad.setColorAt(0.0, QColor(255, 69, 58, 22))
        low_grad.setColorAt(1.0, QColor(255, 69, 58, 8))
        painter.fillRect(low_band, low_grad)

        high_band = QRectF(plot.left(), plot.top(), plot.width(), max(0.0, y_180 - plot.top()))
        high_grad = QLinearGradient(0, plot.top(), 0, y_180)
        high_grad.setColorAt(0.0, QColor(255, 69, 58, 6))
        high_grad.setColorAt(1.0, QColor(255, 69, 58, 16))
        painter.fillRect(high_band, high_grad)

        mid_pen = QPen(QColor(176, 192, 214, 18), 0.8, Qt.PenStyle.DotLine)
        painter.setPen(mid_pen)
        painter.drawLine(QPointF(plot.left(), y_125), QPointF(plot.right(), y_125))

        for frac in (0.25, 0.50, 0.75):
            vx = plot.left() + plot.width() * frac
            painter.drawLine(QPointF(vx, plot.top()), QPointF(vx, plot.bottom()))

        painter.restore()

        ref_pen_hi = QPen(QColor(253, 186, 18, 62), 1.0, Qt.PenStyle.DashLine)
        ref_pen_lo = QPen(QColor(255, 105, 97, 68), 1.0, Qt.PenStyle.DashLine)
        label_font = QFont("DM Sans", 8, QFont.Weight.DemiBold)
        painter.setFont(label_font)

        painter.setPen(ref_pen_hi)
        painter.drawLine(QPointF(plot.left(), y_180), QPointF(plot.right(), y_180))
        painter.setPen(QColor(200, 214, 234, 178))
        painter.drawText(
            QRectF(2, y_180 - 7, pad_l - 6, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "180",
        )

        painter.setPen(ref_pen_lo)
        painter.drawLine(QPointF(plot.left(), y_70), QPointF(plot.right(), y_70))
        painter.setPen(QColor(200, 214, 234, 178))
        painter.drawText(
            QRectF(2, y_70 - 7, pad_l - 6, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "70",
        )

        painter.setPen(QPen(QColor(176, 192, 214, 26), 1.0))
        painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))

        self._points.clear()
        self._bar_items.clear()
        self._event_markers.clear()

        if not self._readings:
            painter.setPen(QColor(176, 192, 214, 140))
            painter.setFont(QFont("DM Sans", 9))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, self.i18n.t("no_data_range"))
            return

        max_ep = int(self._readings[0]["epoch"])
        for r in self._readings:
            ep_val = int(r["epoch"])
            if ep_val > max_ep:
                max_ep = ep_val

        now_ts = max(time.time(), float(max_ep))
        start_ts = now_ts - self._hours * 3600
        span_x = max(1.0, float(now_ts - start_ts))

        for r in self._readings:
            x_ratio = (float(r["epoch"]) - start_ts) / span_x
            x = plot.left() + max(0.0, min(1.0, x_ratio)) * plot.width()
            y = map_y(float(r["value"]))
            self._points.append((QPointF(x, y), r))

        latest_color = get_glucose_color(int(self._readings[-1]["value"]))

        segments: List[List[Tuple[QPointF, Dict[str, Any]]]] = []
        current_seg: List[Tuple[QPointF, Dict[str, Any]]] = []
        for item in self._points:
            if current_seg and (int(item[1]["epoch"]) - int(current_seg[-1][1]["epoch"])) > 960:
                segments.append(current_seg)
                current_seg = [item]
            else:
                current_seg.append(item)
        if current_seg:
            segments.append(current_seg)

        if self._chart_mode in ("line_dots", "smooth_area"):
            for seg in segments:
                if len(seg) >= 2:
                    if self._chart_mode == "smooth_area":
                        line_path = self._build_smooth_path(seg, plot)
                    else:
                        line_path = QPainterPath(seg[0][0])
                        for pt, _ in seg[1:]:
                            line_path.lineTo(pt)

                    fill_path = QPainterPath(line_path)
                    fill_path.lineTo(QPointF(seg[-1][0].x(), plot.bottom()))
                    fill_path.lineTo(QPointF(seg[0][0].x(), plot.bottom()))
                    fill_path.closeSubpath()

                    grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
                    c_top = QColor(latest_color)
                    c_mid = QColor(latest_color)
                    if self._chart_mode == "smooth_area":
                        c_top.setAlpha(96)
                        c_mid.setAlpha(32)
                    else:
                        c_top.setAlpha(56)
                        c_mid.setAlpha(18)
                    c_bot = QColor(latest_color)
                    c_bot.setAlpha(0)
                    grad.setColorAt(0.0, c_top)
                    grad.setColorAt(0.55, c_mid)
                    grad.setColorAt(1.0, c_bot)
                    painter.fillPath(fill_path, grad)

                    glow_c = QColor(latest_color)
                    if self._chart_mode == "smooth_area":
                        glow_c.setAlpha(56)
                        line_color = QColor(latest_color)
                        line_color.setAlpha(242)
                        line_w = 2.15
                    else:
                        glow_c.setAlpha(36)
                        line_color = QColor(248, 250, 252, 185)
                        line_w = 1.65

                    glow_pen = QPen(glow_c, line_w + 3.2)
                    glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    glow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(glow_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(line_path)

                    line_pen = QPen(line_color, line_w)
                    line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    line_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(line_pen)
                    painter.drawPath(line_path)

        elif self._chart_mode == "step_bars":
            buckets = aggregate_bar_buckets(self._readings, start_ts, now_ts, self._hours)
            if self._hours <= 1:
                max_slots = 12
            elif self._hours <= 3:
                max_slots = 36
            else:
                max_slots = 24
            slot_pitch = plot.width() / float(max(12, max_slots))
            bar_w = max(3.8, min(9.8, slot_pitch * 0.68))

            for bucket in buckets:
                x_ratio = (float(bucket["center_epoch"]) - start_ts) / span_x
                bx = plot.left() + max(0.0, min(1.0, x_ratio)) * plot.width()
                bx = max(plot.left() + bar_w / 2.0, min(plot.right() - bar_w / 2.0, bx))
                avg_v = float(bucket["avg_value"])
                by = map_y(avg_v)
                bar_h = max(3.0, plot.bottom() - by)
                bar_rect = QRectF(bx - bar_w / 2.0, by, bar_w, bar_h)

                base_c = get_glucose_color(int(round(avg_v)))
                b_grad = QLinearGradient(0, bar_rect.top(), 0, bar_rect.bottom())
                top_c = QColor(base_c)
                top_c.setAlpha(228)
                mid_c = QColor(base_c)
                mid_c.setAlpha(128)
                bot_c = QColor(base_c)
                bot_c.setAlpha(38)
                b_grad.setColorAt(0.0, top_c)
                b_grad.setColorAt(0.55, mid_c)
                b_grad.setColorAt(1.0, bot_c)

                b_path = _top_rounded_rect_path(bar_rect, min(3.2, bar_w / 2.0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(b_grad)
                painter.drawPath(b_path)

                edge_c = QColor(base_c)
                edge_c.setAlpha(85)
                painter.setPen(QPen(edge_c, 0.8))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(b_path)

                cap_c = QColor(base_c)
                cap_c.setAlpha(255)
                painter.setPen(QPen(cap_c, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(
                    QPointF(bar_rect.left() + 1.0, bar_rect.top() + 0.9),
                    QPointF(bar_rect.right() - 1.0, bar_rect.top() + 0.9),
                )

                if int(bucket["count"]) > 1 and (float(bucket["max_value"]) - float(bucket["min_value"])) >= 12.0:
                    y_hi = map_y(float(bucket["max_value"]))
                    y_lo = map_y(float(bucket["min_value"]))
                    whisker_pen = QPen(QColor(248, 250, 252, 105), 1.1)
                    painter.setPen(whisker_pen)
                    painter.drawLine(QPointF(bx, y_hi), QPointF(bx, y_lo))
                    painter.drawLine(QPointF(bx - 1.8, y_hi), QPointF(bx + 1.8, y_hi))
                    painter.drawLine(QPointF(bx - 1.8, y_lo), QPointF(bx + 1.8, y_lo))

                self._bar_items.append((bar_rect, QPointF(bx, by), bucket))

        dot_radius = self._dot_radius_for_hours()
        if self._chart_mode == "dots_only":
            dot_radius = dot_radius + 0.5

        last_idx = len(self._points) - 1
        last_drawn_x = -9999.0
        min_dot_dx = 0.0
        if self._hours >= 12:
            min_dot_dx = 2.1
        for idx, (pt, r) in enumerate(self._points):
            c = get_glucose_color(int(r["value"]))
            if idx == last_idx:
                if self._chart_mode != "step_bars":
                    beacon_grad = QRadialGradient(pt, 8.5)
                    b_in = QColor(c)
                    b_in.setAlpha(115)
                    b_out = QColor(c)
                    b_out.setAlpha(0)
                    beacon_grad.setColorAt(0.0, b_in)
                    beacon_grad.setColorAt(1.0, b_out)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(beacon_grad)
                    painter.drawEllipse(pt, 8.5, 8.5)

                    painter.setPen(QPen(QColor(248, 250, 252, 225), 1.3))
                    painter.setBrush(c)
                    painter.drawEllipse(pt, 3.4, 3.4)
            elif self._chart_mode != "step_bars":
                if self._chart_mode == "smooth_area" and self._hours >= 12:
                    continue
                if min_dot_dx > 0.0 and (pt.x() - last_drawn_x) < min_dot_dx:
                    continue
                last_drawn_x = pt.x()
                if self._chart_mode == "dots_only":
                    aura = QColor(c)
                    aura.setAlpha(46)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(aura)
                    painter.drawEllipse(pt, dot_radius + 1.8, dot_radius + 1.8)
                painter.setPen(QPen(QColor(8, 18, 34, 210), 0.9))
                painter.setBrush(c)
                painter.drawEllipse(pt, dot_radius, dot_radius)

        placed_positions: List[Tuple[float, float]] = []
        for ev in self._events:
            if not self._event_is_visible(ev):
                continue
            ev_ep = float(ev["event_epoch"])
            if ev_ep < start_ts or ev_ep > now_ts:
                continue
            x_ratio = (ev_ep - start_ts) / span_x
            ex = plot.left() + max(0.0, min(1.0, x_ratio)) * plot.width()

            ev_type = str(ev.get("event_type", "health")).lower()
            if ev_type == "bgm" and float(ev.get("value", 0)) > 20:
                ey = map_y(float(ev["value"]))
            elif ev_type == "carb":
                ey = plot.bottom() - 8.0
            elif ev_type == "insulin":
                ey = plot.top() + 8.0
            elif ev_type == "exercise":
                ey = plot.bottom() - 20.0
            else:
                ey = plot.top() + 20.0

            if ev_type != "bgm":
                overlap_count = 0
                for px_old, py_old in placed_positions:
                    if abs(px_old - ex) < 9.0 and abs(py_old - ey) < 9.0:
                        overlap_count += 1
                if overlap_count > 0:
                    shift = min(overlap_count, 2) * 9.0
                    if ey > plot.center().y():
                        ey = max(plot.top() + 10.0, ey - shift)
                    else:
                        ey = min(plot.bottom() - 10.0, ey + shift)

            placed_positions.append((ex, ey))
            ep_pt = QPointF(ex, ey)
            self._event_markers.append((ep_pt, ev))
            self._draw_event_shape(painter, ep_pt, ev, False)

        painter.setPen(QColor(186, 204, 226, 158))
        painter.setFont(QFont("DM Sans", 8))
        start_label = datetime.fromtimestamp(start_ts).strftime("%H:%M")
        mid_label = datetime.fromtimestamp(start_ts + span_x / 2.0).strftime("%H:%M")
        end_label = datetime.fromtimestamp(now_ts).strftime("%H:%M")

        painter.drawText(QRectF(plot.left(), plot.bottom() + 4, 44, 14), Qt.AlignmentFlag.AlignLeft, start_label)
        painter.drawText(QRectF(plot.center().x() - 22, plot.bottom() + 4, 44, 14), Qt.AlignmentFlag.AlignCenter, mid_label)
        painter.drawText(QRectF(plot.right() - 44, plot.bottom() + 4, 44, 14), Qt.AlignmentFlag.AlignRight, end_label)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cached_pix = self._ensure_static_cache()
        painter.drawPixmap(0, 0, cached_pix)

        if self._waves and self._points:
            if self._chart_mode == "step_bars" and self._bar_items:
                last_pt = self._bar_items[-1][1]
            else:
                last_pt = self._points[-1][0]
            now_mono = time.monotonic()
            for w in self._waves:
                elapsed = now_mono - w["start"]
                if 0.0 <= elapsed <= w["duration"]:
                    prog = elapsed / w["duration"]
                    eased = 1.0 - math.pow(1.0 - prog, 2.2)
                    wave_r = 3.6 + eased * 6.0
                    alpha = int(max(0.0, (1.0 - prog) * 185.0))
                    wc = QColor(w["color"])
                    wc.setAlpha(alpha)
                    painter.setPen(QPen(wc, 1.4))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(last_pt, wave_r, wave_r)

        rect = QRectF(self.rect())
        plot = self._last_plot_rect

        if self._hovered_event is not None:
            h_pt, h_ev = self._hovered_event
            ev_type = str(h_ev.get("event_type", "health")).lower()
            h_color = EVENT_COLORS.get(ev_type, QColor("#F8FAFC"))
            self._draw_event_shape(painter, h_pt, h_ev, True)
            tip_text = self._format_event_tooltip(h_ev)
            self._draw_tooltip(painter, rect, h_pt, tip_text, h_color)
        elif self._hovered_bar is not None:
            b_rect, b_top, bucket = self._hovered_bar
            avg_v = float(bucket["avg_value"])
            h_color = get_glucose_color(int(round(avg_v)))
            if plot.isValid():
                cross_pen = QPen(QColor(248, 250, 252, 48), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(cross_pen)
                painter.drawLine(QPointF(b_top.x(), plot.top()), QPointF(b_top.x(), plot.bottom()))
            hi_path = _top_rounded_rect_path(b_rect, min(3.2, b_rect.width() / 2.0))
            painter.setPen(QPen(QColor(248, 250, 252, 230), 1.25))
            painter.setBrush(QColor(255, 255, 255, 42))
            painter.drawPath(hi_path)
            if int(bucket["count"]) > 1:
                t1 = datetime.fromtimestamp(int(bucket["start_epoch"])).strftime("%H:%M")
                t2 = datetime.fromtimestamp(int(bucket["end_epoch"])).strftime("%H:%M")
                lo_i = int(round(float(bucket["min_value"])))
                hi_i = int(round(float(bucket["max_value"])))
                tip_text = f"Ø {int(round(avg_v))} ({lo_i}–{hi_i}) · {t1}–{t2}"
            else:
                t_str = datetime.fromtimestamp(int(bucket["start_epoch"])).strftime("%H:%M")
                tip_text = f"{int(round(avg_v))} mg/dL · {t_str}"
            self._draw_tooltip(painter, rect, b_top, tip_text, h_color)
        elif self._hovered_point is not None:
            h_pt, h_r = self._hovered_point
            h_color = get_glucose_color(int(h_r["value"]))
            if plot.isValid():
                cross_pen = QPen(QColor(248, 250, 252, 52), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(cross_pen)
                painter.drawLine(QPointF(h_pt.x(), plot.top()), QPointF(h_pt.x(), plot.bottom()))
            aura = QColor(h_color)
            aura.setAlpha(72)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(aura)
            painter.drawEllipse(h_pt, 7.2, 7.2)
            painter.setPen(QPen(QColor(248, 250, 252, 235), 1.5))
            painter.setBrush(h_color)
            painter.drawEllipse(h_pt, 4.2, 4.2)
            t_str = datetime.fromtimestamp(int(h_r["epoch"])).strftime("%H:%M")
            tip_text = f"{h_r['value']} mg/dL · {t_str}"
            self._draw_tooltip(painter, rect, h_pt, tip_text, h_color)

    @staticmethod
    def _draw_tooltip(
        painter: QPainter,
        bounds: QRectF,
        anchor: QPointF,
        text: str,
        border_color: QColor,
    ) -> None:
        tip_font = QFont("DM Sans", 8, QFont.Weight.DemiBold)
        painter.setFont(tip_font)
        fm = painter.fontMetrics()
        tip_w = fm.horizontalAdvance(text) + 18
        tip_h = 23

        tx = max(6.0, min(bounds.width() - tip_w - 6.0, anchor.x() - tip_w / 2.0))
        ty = anchor.y() - tip_h - 11.0
        if ty < 4.0:
            ty = anchor.y() + 11.0

        tip_rect = QRectF(tx, ty, tip_w, tip_h)
        shadow_path = QPainterPath()
        shadow_path.addRoundedRect(tip_rect.translated(0.0, 2.0), 8.5, 8.5)
        painter.fillPath(shadow_path, QColor(2, 6, 16, 130))

        tip_path = QPainterPath()
        tip_path.addRoundedRect(tip_rect, 8.5, 8.5)
        painter.fillPath(tip_path, QColor(12, 25, 46, 248))
        painter.setPen(QPen(border_color, 1.15))
        painter.drawPath(tip_path)
        painter.setPen(QColor("#F8FAFC"))
        painter.drawText(tip_rect, Qt.AlignmentFlag.AlignCenter, text)
