from datetime import datetime
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from wilsung_ai.i18n import I18nManager
from wilsung_ai.storage import GlucoseStorage


CATEGORY_SPECS: Dict[str, Dict[str, Any]] = {
    "carb": {
        "amount_key": "input_amount_carb",
        "min": 1.0,
        "max": 300.0,
        "step": 5.0,
        "default": 40.0,
        "unit": "g",
        "presets": [15, 30, 45, 60],
        "subtypes": [("fast", "sub_fast"), ("medium", "sub_medium"), ("slow", "sub_slow")],
        "allow_plan": True,
    },
    "insulin": {
        "amount_key": "input_amount_insulin",
        "min": 0.5,
        "max": 80.0,
        "step": 0.5,
        "default": 4.0,
        "unit": "U",
        "presets": [1, 2, 4, 6],
        "subtypes": [("bolus", "sub_bolus"), ("basal", "sub_basal")],
        "allow_plan": True,
    },
    "exercise": {
        "amount_key": "input_amount_exercise",
        "min": 5.0,
        "max": 240.0,
        "step": 5.0,
        "default": 30.0,
        "unit": "min",
        "presets": [15, 30, 45, 60],
        "subtypes": [("cardio", "sub_cardio"), ("strength", "sub_strength")],
        "allow_plan": True,
    },
    "health": {
        "amount_key": "input_amount_health",
        "min": 0.5,
        "max": 16.0,
        "step": 0.5,
        "default": 7.5,
        "unit": "h",
        "presets": [5, 6.5, 7.5, 8.5],
        "subtypes": [("sleep", "sub_sleep"), ("stress", "sub_stress"), ("illness", "sub_illness")],
        "allow_plan": True,
    },
    "bgm": {
        "amount_key": "input_amount_bgm",
        "min": 30.0,
        "max": 450.0,
        "step": 1.0,
        "default": 120.0,
        "unit": "mg/dL",
        "presets": [70, 100, 140, 180],
        "subtypes": [("fingerstick", "sub_fingerstick")],
        "allow_plan": False,
    },
}


class EventInputPanel(QFrame):
    events_changed = pyqtSignal()
    layout_resized = pyqtSignal()

    def __init__(
        self,
        storage: GlucoseStorage,
        i18n: I18nManager,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.storage = storage
        self.i18n = i18n
        self._category = "carb"
        self._time_mode = "now"
        self._cat_buttons: Dict[str, QPushButton] = {}
        self._time_buttons: Dict[str, QPushButton] = {}
        self._preset_buttons: List[QPushButton] = []

        self.setObjectName("eventDrawer")
        self._build_ui()
        self._select_category("carb")
        self._select_time_mode("now")
        self.retranslate_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            '''
            QFrame#eventDrawer {
                background-color: rgba(8, 18, 34, 215);
                border: 1px solid rgba(253, 186, 18, 34);
                border-radius: 14px;
            }
            QPushButton { outline: none; }
            QPushButton:focus { outline: none; }
            QPushButton.catBtn {
                background-color: rgba(24, 45, 79, 140);
                color: #B0C0D6;
                border: 1px solid rgba(255, 255, 255, 14);
                border-radius: 9px;
                padding: 4px 7px;
                font-size: 10px;
                font-weight: 600;
            }
            QPushButton.catBtn:hover {
                background-color: rgba(253, 186, 18, 28);
                color: #F8FAFC;
            }
            QPushButton.catBtn:checked {
                background-color: #FDBA12;
                color: #0B172A;
                border: 1px solid #FDBA12;
            }
            QPushButton.presetBtn {
                background-color: rgba(24, 45, 79, 130);
                color: #E2E8F0;
                border: 1px solid rgba(255, 255, 255, 14);
                border-radius: 8px;
                padding: 3px 8px;
                font-size: 10px;
                font-weight: 600;
            }
            QPushButton.presetBtn:hover {
                background-color: rgba(253, 186, 18, 36);
                color: #F8FAFC;
            }
            QPushButton.timeBtn {
                background-color: rgba(24, 45, 79, 140);
                color: #B0C0D6;
                border: 1px solid rgba(255, 255, 255, 14);
                border-radius: 8px;
                padding: 4px 6px;
                font-size: 10px;
                font-weight: 600;
            }
            QPushButton.timeBtn:checked {
                background-color: #FDBA12;
                color: #0B172A;
                border: 1px solid #FDBA12;
            }
            QPushButton.submitBtn {
                background-color: #FDBA12;
                color: #0B172A;
                border: none;
                border-radius: 10px;
                padding: 6px 14px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton.submitBtn:hover {
                background-color: #FFD23F;
            }
            QPushButton.planOkBtn {
                background-color: rgba(253, 186, 18, 42);
                color: #FDBA12;
                border: none;
                border-radius: 6px;
                padding: 2px 6px;
                font-size: 10px;
                font-weight: 700;
            }
            QPushButton.planNoBtn {
                background-color: rgba(255, 69, 58, 42);
                color: #FF6961;
                border: none;
                border-radius: 6px;
                padding: 2px 6px;
                font-size: 10px;
                font-weight: 700;
            }
            QDoubleSpinBox, QComboBox, QLineEdit {
                background-color: #0D1C34;
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 22);
                border-radius: 8px;
                padding: 4px 8px;
                font-size: 11px;
                min-height: 22px;
            }
            QDoubleSpinBox:focus, QComboBox:focus, QLineEdit:focus {
                border: 1px solid #FDBA12;
            }
            '''
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(7)

        self.title_lbl = QLabel()
        self.title_lbl.setFont(QFont("DM Sans", 10, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #FDBA12;")
        root.addWidget(self.title_lbl)

        cat_row = QHBoxLayout()
        cat_row.setSpacing(4)
        self._cat_group = QButtonGroup(self)
        self._cat_group.setExclusive(True)
        for cat in ("carb", "insulin", "exercise", "health", "bgm"):
            btn = QPushButton()
            btn.setProperty("class", "catBtn")
            btn.setCheckable(True)
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, c=cat: self._select_category(c))
            self._cat_group.addButton(btn)
            self._cat_buttons[cat] = btn
            cat_row.addWidget(btn)
        root.addLayout(cat_row)

        self.preset_row = QHBoxLayout()
        self.preset_row.setSpacing(4)
        for _ in range(4):
            pbtn = QPushButton()
            pbtn.setProperty("class", "presetBtn")
            pbtn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._preset_buttons.append(pbtn)
            self.preset_row.addWidget(pbtn)
        root.addLayout(self.preset_row)

        val_row = QHBoxLayout()
        val_row.setSpacing(6)
        self.amount_lbl = QLabel()
        self.amount_lbl.setStyleSheet("font-size: 10px; color: #B0C0D6;")
        val_row.addWidget(self.amount_lbl)

        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setDecimals(1)
        val_row.addWidget(self.amount_spin, 1)
        root.addLayout(val_row)

        sub_row = QHBoxLayout()
        sub_row.setSpacing(6)
        self.subtype_combo = QComboBox()
        sub_row.addWidget(self.subtype_combo, 1)

        self.intensity_combo = QComboBox()
        self.intensity_combo.addItem("", "low")
        self.intensity_combo.addItem("", "medium")
        self.intensity_combo.addItem("", "high")
        self.intensity_combo.setCurrentIndex(1)
        sub_row.addWidget(self.intensity_combo, 1)
        root.addLayout(sub_row)

        time_row = QHBoxLayout()
        time_row.setSpacing(4)
        self._time_group = QButtonGroup(self)
        self._time_group.setExclusive(True)
        for mode in ("now", "past", "plan"):
            tbtn = QPushButton()
            tbtn.setProperty("class", "timeBtn")
            tbtn.setCheckable(True)
            tbtn.setAutoDefault(False)
            tbtn.setDefault(False)
            tbtn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            tbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            tbtn.clicked.connect(lambda checked=False, m=mode: self._select_time_mode(m))
            self._time_group.addButton(tbtn)
            self._time_buttons[mode] = tbtn
            time_row.addWidget(tbtn)
        root.addLayout(time_row)

        self.offset_widget = QWidget()
        off_row = QHBoxLayout(self.offset_widget)
        off_row.setContentsMargins(0, 0, 0, 0)
        off_row.setSpacing(6)
        self.offset_lbl = QLabel()
        self.offset_lbl.setStyleSheet("font-size: 10px; color: #B0C0D6;")
        off_row.addWidget(self.offset_lbl)
        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setDecimals(1)
        self.offset_spin.setSingleStep(0.5)
        self.offset_spin.setRange(0.5, 24.0)
        self.offset_spin.setValue(1.0)
        off_row.addWidget(self.offset_spin, 1)
        root.addWidget(self.offset_widget)

        self.note_input = QLineEdit()
        root.addWidget(self.note_input)

        act_row = QHBoxLayout()
        self.feedback_lbl = QLabel("")
        self.feedback_lbl.setStyleSheet("font-size: 10px; color: #FDBA12;")
        act_row.addWidget(self.feedback_lbl, 1)

        self.submit_btn = QPushButton()
        self.submit_btn.setProperty("class", "submitBtn")
        self.submit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.submit_btn.clicked.connect(self._on_submit)
        act_row.addWidget(self.submit_btn)
        root.addLayout(act_row)

        self.pending_header = QLabel()
        self.pending_header.setStyleSheet("font-size: 10px; font-weight: 700; color: #B0C0D6; margin-top: 4px;")
        root.addWidget(self.pending_header)

        self.pending_container = QVBoxLayout()
        self.pending_container.setSpacing(4)
        root.addLayout(self.pending_container)

    def _select_category(self, cat: str) -> None:
        self._category = cat
        if cat in self._cat_buttons and not self._cat_buttons[cat].isChecked():
            self._cat_buttons[cat].setChecked(True)

        spec = CATEGORY_SPECS[cat]
        self.amount_spin.setRange(float(spec["min"]), float(spec["max"]))
        self.amount_spin.setSingleStep(float(spec["step"]))
        self.amount_spin.setValue(float(spec["default"]))

        presets = spec["presets"]
        unit = spec["unit"]
        for idx, pbtn in enumerate(self._preset_buttons):
            val = presets[idx]
            pbtn.setText(f"{val}{unit}")
            try:
                pbtn.clicked.disconnect()
            except Exception:
                pass
            pbtn.clicked.connect(lambda checked=False, v=val: self.amount_spin.setValue(float(v)))

        self.intensity_combo.setVisible(cat == "exercise")
        allow_plan = bool(spec.get("allow_plan", True))
        self._time_buttons["plan"].setVisible(allow_plan)
        self._time_buttons["plan"].setEnabled(allow_plan)
        if not allow_plan and self._time_mode == "plan":
            self._select_time_mode("now")

        self._populate_subtypes()
        self.amount_lbl.setText(self.i18n.t(spec["amount_key"]))
        self.layout_resized.emit()

    def _populate_subtypes(self) -> None:
        spec = CATEGORY_SPECS[self._category]
        self.subtype_combo.clear()
        for code, key in spec["subtypes"]:
            self.subtype_combo.addItem(self.i18n.t(key), code)

    def _select_time_mode(self, mode: str) -> None:
        spec = CATEGORY_SPECS[self._category]
        if mode == "plan" and not bool(spec.get("allow_plan", True)):
            mode = "now"

        self._time_mode = mode
        if mode in self._time_buttons and not self._time_buttons[mode].isChecked():
            self._time_buttons[mode].setChecked(True)

        if mode == "now":
            self.offset_widget.hide()
            self.submit_btn.setText(self.i18n.t("input_save_btn"))
        elif mode == "past":
            self.offset_widget.show()
            self.offset_spin.setRange(0.5, 24.0)
            self.offset_lbl.setText(self.i18n.t("input_offset_past"))
            self.submit_btn.setText(self.i18n.t("input_save_btn"))
        else:
            self.offset_widget.show()
            self.offset_spin.setRange(0.5, 12.0)
            self.offset_lbl.setText(self.i18n.t("input_offset_plan"))
            self.submit_btn.setText(self.i18n.t("input_plan_btn"))
        self.layout_resized.emit()

    def retranslate_ui(self) -> None:
        t = self.i18n.t
        self.title_lbl.setText(t("input_title"))
        self._cat_buttons["carb"].setText(t("input_cat_carb"))
        self._cat_buttons["insulin"].setText(t("input_cat_insulin"))
        self._cat_buttons["exercise"].setText(t("input_cat_exercise"))
        self._cat_buttons["health"].setText(t("input_cat_health"))
        self._cat_buttons["bgm"].setText(t("input_cat_bgm"))

        self._time_buttons["now"].setText(t("input_time_now"))
        self._time_buttons["past"].setText(t("input_time_past"))
        self._time_buttons["plan"].setText(t("input_time_plan"))

        self.intensity_combo.setItemText(0, t("int_low"))
        self.intensity_combo.setItemText(1, t("int_medium"))
        self.intensity_combo.setItemText(2, t("int_high"))

        self.note_input.setPlaceholderText(t("input_note_placeholder"))
        self.pending_header.setText(t("input_pending_title"))

        spec = CATEGORY_SPECS[self._category]
        self.amount_lbl.setText(t(spec["amount_key"]))
        self._populate_subtypes()
        self._select_time_mode(self._time_mode)
        self.refresh_pending_plans()

    def _on_submit(self) -> None:
        spec = CATEGORY_SPECS[self._category]
        val = float(self.amount_spin.value())
        subtype = str(self.subtype_combo.currentData())
        intensity = str(self.intensity_combo.currentData())
        note = self.note_input.text().strip()

        offset_h = 0.0
        if self._time_mode == "past":
            offset_h = -float(self.offset_spin.value())
        elif self._time_mode == "plan" and bool(spec.get("allow_plan", True)):
            offset_h = float(self.offset_spin.value())

        duration_min = 0.0
        if self._category == "exercise":
            duration_min = val

        try:
            ev = self.storage.add_manual_event(
                event_type=self._category,
                value=val,
                subtype=subtype,
                unit=str(spec["unit"]),
                duration_min=duration_min,
                intensity=intensity,
                offset_hours=offset_h,
                note=note,
            )
            self.note_input.clear()
            if ev["status"] == "PLANNED":
                self.feedback_lbl.setText(self.i18n.t("input_planned_ok"))
            else:
                self.feedback_lbl.setText(self.i18n.t("input_saved_ok"))
            self.feedback_lbl.setStyleSheet("font-size: 10px; color: #FDBA12;")
            self.refresh_pending_plans()
            self.events_changed.emit()
        except Exception as exc:
            self.feedback_lbl.setText(str(exc))
            self.feedback_lbl.setStyleSheet("font-size: 10px; color: #FF453A;")

    def refresh_pending_plans(self) -> None:
        while self.pending_container.count() > 0:
            item = self.pending_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        plans = self.storage.get_pending_plans()
        if not plans:
            empty_lbl = QLabel(self.i18n.t("input_no_pending"))
            empty_lbl.setStyleSheet("font-size: 10px; color: #7D91AD;")
            self.pending_container.addWidget(empty_lbl)
            self.layout_resized.emit()
            return

        for p in plans[:4]:
            row_w = QWidget()
            row_l = QHBoxLayout(row_w)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.setSpacing(4)

            t_str = datetime.fromtimestamp(int(p["event_epoch"])).strftime("%H:%M")
            ev_type = str(p["event_type"])
            val = float(p["value"])
            unit = str(p.get("unit", ""))
            status_tag = self.i18n.t("status_planned")
            if p["status"] == "AWAITING_CONFIRMATION":
                status_tag = self.i18n.t("status_awaiting")

            info = QLabel(f"{t_str} · {ev_type} {val:g}{unit} ({status_tag})")
            info.setStyleSheet("font-size: 10px; color: #E2E8F0;")
            row_l.addWidget(info, 1)

            pid = str(p["id"])
            ok_btn = QPushButton("✓")
            ok_btn.setProperty("class", "planOkBtn")
            ok_btn.setToolTip(self.i18n.t("input_confirm"))
            ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            ok_btn.clicked.connect(lambda checked=False, plan_id=pid: self._confirm(plan_id))
            row_l.addWidget(ok_btn)

            no_btn = QPushButton("×")
            no_btn.setProperty("class", "planNoBtn")
            no_btn.setToolTip(self.i18n.t("input_cancel"))
            no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            no_btn.clicked.connect(lambda checked=False, plan_id=pid: self._cancel(plan_id))
            row_l.addWidget(no_btn)

            self.pending_container.addWidget(row_w)
        self.layout_resized.emit()

    def _confirm(self, plan_id: str) -> None:
        if self.storage.confirm_plan(plan_id):
            self.refresh_pending_plans()
            self.events_changed.emit()

    def _cancel(self, plan_id: str) -> None:
        if self.storage.cancel_plan(plan_id):
            self.refresh_pending_plans()
            self.events_changed.emit()
