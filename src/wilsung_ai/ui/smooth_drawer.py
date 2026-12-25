from typing import Optional

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, pyqtSignal
from PyQt6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget


class SmoothDrawer(QWidget):
    height_changed = pyqtSignal()

    def __init__(self, content: QWidget, duration_ms: int = 220, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.content = content
        self._duration_ms = duration_ms
        self._expanded = False

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.content)

        self.setMaximumHeight(0)
        self.setVisible(False)

        self._anim = QPropertyAnimation(self, b"maximumHeight", self)
        self._anim.setDuration(self._duration_ms)
        self._anim.valueChanged.connect(self._on_anim_tick)
        self._anim.finished.connect(self._on_anim_finished)

    @property
    def is_expanded(self) -> bool:
        return self._expanded

    def _measure_content_height(self) -> int:
        self.content.ensurePolished()
        if self.content.layout() is not None:
            self.content.layout().activate()
        hint = self.content.sizeHint().height()
        min_hint = self.content.minimumSizeHint().height()
        return max(1, hint, min_hint)

    def set_expanded(self, expanded: bool, animated: bool = True) -> None:
        self._expanded = bool(expanded)
        self._anim.stop()

        if not animated:
            if self._expanded:
                self.setVisible(True)
                self.setMaximumHeight(16777215)
            else:
                self.setMaximumHeight(0)
                self.setVisible(False)
            self.height_changed.emit()
            return

        if self._expanded:
            self.setVisible(True)
            start_h = self.height()
            if self.maximumHeight() == 0:
                start_h = 0
            target_h = self._measure_content_height()
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.setStartValue(start_h)
            self._anim.setEndValue(target_h)
            self._anim.start()
        else:
            start_h = self.height()
            if start_h <= 0:
                start_h = self._measure_content_height()
            self.setMaximumHeight(start_h)
            self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
            self._anim.setStartValue(start_h)
            self._anim.setEndValue(0)
            self._anim.start()

    def refresh_expanded_height(self) -> None:
        if self._expanded and self._anim.state() != QPropertyAnimation.State.Running:
            self.setMaximumHeight(16777215)
            self.height_changed.emit()

    def _on_anim_tick(self, _value) -> None:
        self.updateGeometry()
        self.height_changed.emit()

    def _on_anim_finished(self) -> None:
        if self._expanded:
            self.setMaximumHeight(16777215)
        else:
            self.setMaximumHeight(0)
            self.setVisible(False)
        self.updateGeometry()
        self.height_changed.emit()
