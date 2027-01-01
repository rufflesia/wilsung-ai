from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt
from PyQt6.QtGui import QFont, QIcon, QMovie
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from wirsung_ai.i18n import I18nManager
from wirsung_ai.ui.hidpi import build_crisp_window_icon, render_movie_frame_crisp


class GuideDialog(QDialog):
    def __init__(self, i18n: I18nManager, assets_dir: Path, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.i18n = i18n
        self.assets_dir = Path(assets_dir)
        self._step = 0
        self._movie: Optional[QMovie] = None
        self._steps: List[Tuple[str, str, str]] = [
            ("step1_open_share.gif", "guide_step1_title", "guide_step1_desc"),
            ("step2_add_follower.gif", "guide_step2_title", "guide_step2_desc"),
            ("step3_sign_in.gif", "guide_step3_title", "guide_step3_desc"),
        ]
        self._dots: List[QLabel] = []

        self.setModal(True)
        self.setFixedWidth(408)
        win_icon = build_crisp_window_icon(self.assets_dir.parent)
        if not win_icon.isNull():
            self.setWindowIcon(win_icon)

        self._build_ui()
        self._render_step()

        self.setWindowOpacity(0.0)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(180)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.start()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            '''
            QDialog {
                background-color: #0B172A;
                color: #F8FAFC;
                font-family: "DM Sans", "Segoe UI";
            }
            QLabel {
                color: #F8FAFC;
                background: transparent;
            }
            QFrame#gifFrame {
                background-color: #081222;
                border: 1px solid rgba(253, 186, 18, 42);
                border-radius: 16px;
            }
            QPushButton {
                background-color: #162947;
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 16);
                border-radius: 11px;
                padding: 9px 16px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #1F375D;
            }
            QPushButton:disabled {
                color: rgba(176, 192, 214, 90);
                background-color: rgba(22, 41, 71, 90);
            }
            QPushButton.primaryBtn {
                background-color: #FDBA12;
                color: #0B172A;
                border: none;
                font-weight: 700;
            }
            QPushButton.primaryBtn:hover {
                background-color: #FFD23F;
            }
            '''
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        top_row = QHBoxLayout()
        self.header_lbl = QLabel(self.i18n.t("guide_title"))
        self.header_lbl.setFont(QFont("DM Sans", 14, QFont.Weight.Bold))
        top_row.addWidget(self.header_lbl)
        top_row.addStretch()

        self.counter_lbl = QLabel("")
        self.counter_lbl.setStyleSheet("color: #B0C0D6; font-size: 11px; font-weight: 600;")
        top_row.addWidget(self.counter_lbl)
        root.addLayout(top_row)

        gif_frame = QFrame()
        gif_frame.setObjectName("gifFrame")
        gf_lay = QVBoxLayout(gif_frame)
        gf_lay.setContentsMargins(4, 4, 4, 4)

        self.gif_lbl = QLabel()
        self.gif_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gif_lbl.setFixedSize(360, 220)
        gf_lay.addWidget(self.gif_lbl, 0, Qt.AlignmentFlag.AlignCenter)
        root.addWidget(gif_frame)

        text_box = QVBoxLayout()
        text_box.setSpacing(4)

        self.step_title_lbl = QLabel("")
        self.step_title_lbl.setFont(QFont("DM Sans", 13, QFont.Weight.Bold))
        self.step_title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_box.addWidget(self.step_title_lbl)

        self.step_desc_lbl = QLabel("")
        self.step_desc_lbl.setWordWrap(True)
        self.step_desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.step_desc_lbl.setStyleSheet("color: #B0C0D6; font-size: 11px; padding: 0 6px;")
        self.step_desc_lbl.setMinimumHeight(38)
        text_box.addWidget(self.step_desc_lbl)
        root.addLayout(text_box)

        dot_row = QHBoxLayout()
        dot_row.setSpacing(8)
        dot_row.addStretch()
        for _ in self._steps:
            dot = QLabel("●")
            dot.setStyleSheet("font-size: 9px; color: #2A3F5F;")
            self._dots.append(dot)
            dot_row.addWidget(dot)
        dot_row.addStretch()
        root.addLayout(dot_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.prev_btn = QPushButton(self.i18n.t("guide_prev"))
        self.prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_btn.clicked.connect(self._go_prev)
        btn_row.addWidget(self.prev_btn)

        btn_row.addStretch()

        self.next_btn = QPushButton(self.i18n.t("guide_next"))
        self.next_btn.setProperty("class", "primaryBtn")
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(self._go_next)
        btn_row.addWidget(self.next_btn)

        root.addLayout(btn_row)

    def _render_step(self) -> None:
        t = self.i18n.t
        gif_name, title_key, desc_key = self._steps[self._step]
        self.setWindowTitle(t("guide_title"))
        self.counter_lbl.setText(t("guide_step_counter", cur=self._step + 1, total=len(self._steps)))
        self.step_title_lbl.setText(t(title_key))
        self.step_desc_lbl.setText(t(desc_key))

        for idx, dot in enumerate(self._dots):
            if idx == self._step:
                dot.setStyleSheet("font-size: 10px; color: #FDBA12;")
            else:
                dot.setStyleSheet("font-size: 9px; color: #2A3F5F;")

        self.prev_btn.setEnabled(self._step > 0)
        if self._step == len(self._steps) - 1:
            self.next_btn.setText(t("guide_done"))
        else:
            self.next_btn.setText(t("guide_next"))

        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None

        gif_path = self.assets_dir / gif_name
        if gif_path.exists():
            movie = QMovie(str(gif_path))
            movie.setCacheMode(QMovie.CacheMode.CacheAll)
            movie.frameChanged.connect(self._on_movie_frame)
            self._movie = movie
            movie.start()
            self._on_movie_frame(0)

    def _on_movie_frame(self, _frame_number: int) -> None:
        if self._movie is not None:
            render_movie_frame_crisp(self._movie, self.gif_lbl, 360, 220)

    def _go_prev(self) -> None:
        if self._step > 0:
            self._step -= 1
            self._render_step()

    def _go_next(self) -> None:
        if self._step < len(self._steps) - 1:
            self._step += 1
            self._render_step()
        else:
            self.accept()

    def closeEvent(self, event) -> None:
        if self._movie is not None:
            self._movie.stop()
        super().closeEvent(event)
