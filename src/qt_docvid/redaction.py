"""Zero-mutation paint-time visual placeholder obfuscation and leak guardrail for Qt widgets."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from qt_docvid import qt_compat


class RedactionError(RuntimeError):
    """Raised when `forbid_text()` detects an unmasked sensitive string in rendered UI text."""


@dataclass
class WidgetMaskRule:
    """Explicit placeholder mask attached to a single Qt widget."""

    widget: Any
    placeholder: str
    progressive: bool = False


@dataclass
class PatternRule:
    """Regex substitution rule applied visually across descendant widgets and item views."""

    pattern: re.Pattern[str]
    replacement: str


@dataclass
class ForbiddenRule:
    """Leak-check guardrail verified against effective rendered display text."""

    raw: str
    regex: re.Pattern[str] | None = None


def _get_raw_widget_text(widget: Any) -> str | None:
    """Reads the underlying live text from supported Qt text widgets without mutating them."""
    QtWidgets = qt_compat.QtWidgets
    if isinstance(widget, QtWidgets.QLineEdit):
        return str(widget.text())
    if isinstance(widget, QtWidgets.QLabel):
        return str(widget.text())
    if isinstance(widget, QtWidgets.QAbstractButton):
        return str(widget.text())
    if isinstance(widget, QtWidgets.QComboBox):
        return str(widget.currentText())
    if isinstance(widget, (QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit)):
        return str(widget.toPlainText())
    return None


def _is_supported_text_widget(widget: Any) -> bool:
    QtWidgets = qt_compat.QtWidgets
    return isinstance(
        widget,
        (
            QtWidgets.QLineEdit,
            QtWidgets.QLabel,
            QtWidgets.QAbstractButton,
            QtWidgets.QComboBox,
            QtWidgets.QTextEdit,
            QtWidgets.QPlainTextEdit,
        ),
    )


def _apply_patterns(text: str, patterns: list[PatternRule]) -> str:
    out = text
    for rule in patterns:
        out = rule.pattern.sub(rule.replacement, out)
    return out


def _compute_masked_text(
    raw_text: str,
    widget_rule: WidgetMaskRule | None,
    patterns: list[PatternRule],
) -> str:
    if widget_rule is not None:
        if widget_rule.progressive:
            if not raw_text:
                return ""
            target = widget_rule.placeholder
            if len(raw_text) <= len(target):
                return target[: len(raw_text)]
            return target
        return widget_rule.placeholder
    if patterns:
        return _apply_patterns(raw_text, patterns)
    return raw_text


def _build_paint_filter_class() -> type:
    """Lazily constructs the QObject event filter subclass after Qt is loaded."""
    QtCore = qt_compat.QtCore
    QtGui = qt_compat.QtGui
    QtWidgets = qt_compat.QtWidgets

    paint_event_type = qt_compat.qt_enum(QtCore.QEvent, "Type", "Paint")
    text_role = qt_compat.qt_enum(QtGui.QPalette, "ColorRole", "Text")
    window_text_role = qt_compat.qt_enum(QtGui.QPalette, "ColorRole", "WindowText")
    base_role = qt_compat.qt_enum(QtGui.QPalette, "ColorRole", "Base")
    pe_widget = qt_compat.qt_enum(QtWidgets.QStyle, "PrimitiveElement", "PE_Widget")
    pe_line_edit = qt_compat.qt_enum(QtWidgets.QStyle, "PrimitiveElement", "PE_PanelLineEdit")
    se_line_edit = qt_compat.qt_enum(QtWidgets.QStyle, "SubElement", "SE_LineEditContents")
    ce_push_btn = qt_compat.qt_enum(QtWidgets.QStyle, "ControlElement", "CE_PushButton")
    ce_checkbox = qt_compat.qt_enum(QtWidgets.QStyle, "ControlElement", "CE_CheckBox")
    ce_radio = qt_compat.qt_enum(QtWidgets.QStyle, "ControlElement", "CE_RadioButton")
    cc_combo = qt_compat.qt_enum(QtWidgets.QStyle, "ComplexControl", "CC_ComboBox")
    ce_combo_label = qt_compat.qt_enum(QtWidgets.QStyle, "ControlElement", "CE_ComboBoxLabel")
    align_left = qt_compat.qt_enum(QtCore.Qt, "AlignmentFlag", "AlignLeft")
    align_vcenter = qt_compat.qt_enum(QtCore.Qt, "AlignmentFlag", "AlignVCenter")
    text_word_wrap = qt_compat.qt_enum(QtCore.Qt, "TextFlag", "TextWordWrap")
    rich_text_fmt = qt_compat.qt_enum(QtCore.Qt, "TextFormat", "RichText")
    aa_hint = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "Antialiasing")
    text_aa_hint = qt_compat.qt_enum(QtGui.QPainter, "RenderHint", "TextAntialiasing")

    class _VisualMaskFilter(QtCore.QObject):
        """
        Intercepts QEvent.Paint on a target widget (or QAbstractScrollArea viewport) and
        renders native Qt widget chrome with the masked placeholder text — NEVER mutating
        the widget's real underlying value.
        """

        def __init__(self, engine: VisualRedactionEngine, owner_widget: Any, is_viewport: bool = False) -> None:
            super().__init__(owner_widget)
            self._engine = engine
            self._owner = owner_widget
            self._is_viewport = is_viewport

        def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802
            if event.type() != paint_event_type or not self._engine.active:
                return False
            if not qt_compat.is_qobject_valid(self._owner):
                return False

            masked = self._engine.effective_text(self._owner)
            if masked is None:
                return False
            raw = _get_raw_widget_text(self._owner)
            # Only intercept when widget is explicitly masked or regex actually altered the text
            if not self._engine.has_widget_rule(self._owner) and masked == raw:
                return False

            if self._is_viewport:
                return self._paint_text_edit_viewport(watched, masked)
            return self._paint_widget(self._owner, masked)

        def _paint_widget(self, widget: Any, masked_text: str) -> bool:
            painter = QtGui.QPainter(widget)
            painter.setRenderHint(aa_hint, True)
            painter.setRenderHint(text_aa_hint, True)
            try:
                style = widget.style()

                if isinstance(widget, QtWidgets.QLineEdit):
                    opt = QtWidgets.QStyleOptionFrame()
                    widget.initStyleOption(opt)
                    style.drawPrimitive(pe_line_edit, opt, painter, widget)
                    rect = style.subElementRect(se_line_edit, opt, widget)
                    margins = widget.textMargins()
                    rect = rect.adjusted(
                        margins.left() + 2,
                        margins.top(),
                        -margins.right() - 2,
                        -margins.bottom(),
                    )
                    painter.setClipRect(rect)
                    painter.setFont(widget.font())
                    display_text = masked_text
                    if not display_text and widget.placeholderText():
                        display_text = widget.placeholderText()
                        ph_role = qt_compat.qt_enum(QtGui.QPalette, "ColorRole", "PlaceholderText")
                        painter.setPen(widget.palette().color(ph_role))
                    else:
                        painter.setPen(widget.palette().color(text_role))
                    align = widget.alignment() or (align_left | align_vcenter)
                    painter.drawText(rect, int(align), display_text)
                    return True

                if isinstance(widget, QtWidgets.QLabel):
                    opt = QtWidgets.QStyleOption()
                    opt.initFrom(widget)
                    style.drawPrimitive(pe_widget, opt, painter, widget)
                    rect = widget.contentsRect()
                    m = widget.margin()
                    if m > 0:
                        rect = rect.adjusted(m, m, -m, -m)
                    painter.setClipRect(rect)
                    is_rich = widget.textFormat() == rich_text_fmt or (
                        "<" in masked_text and ">" in masked_text and "</" in masked_text
                    )
                    if is_rich:
                        doc = QtGui.QTextDocument()
                        doc.setDefaultFont(widget.font())
                        doc.setDocumentMargin(0)
                        doc.setTextWidth(max(1, rect.width()))
                        col = widget.palette().color(window_text_role).name()
                        doc.setDefaultStyleSheet(f"body, * {{ color: {col}; }}")
                        doc.setHtml(masked_text)
                        painter.save()
                        painter.translate(rect.topLeft())
                        doc.drawContents(painter)
                        painter.restore()
                    else:
                        painter.setFont(widget.font())
                        painter.setPen(widget.palette().color(window_text_role))
                        flags = int(widget.alignment())
                        if widget.wordWrap():
                            flags |= int(text_word_wrap)
                        painter.drawText(rect, flags, masked_text)
                    return True

                if isinstance(widget, QtWidgets.QAbstractButton):
                    opt = QtWidgets.QStyleOptionButton()
                    widget.initStyleOption(opt)
                    opt.text = masked_text
                    if isinstance(widget, QtWidgets.QCheckBox):
                        style.drawControl(ce_checkbox, opt, painter, widget)
                    elif isinstance(widget, QtWidgets.QRadioButton):
                        style.drawControl(ce_radio, opt, painter, widget)
                    else:
                        style.drawControl(ce_push_btn, opt, painter, widget)
                    return True

                if isinstance(widget, QtWidgets.QComboBox):
                    opt = QtWidgets.QStyleOptionComboBox()
                    widget.initStyleOption(opt)
                    opt.currentText = masked_text
                    style.drawComplexControl(cc_combo, opt, painter, widget)
                    style.drawControl(ce_combo_label, opt, painter, widget)
                    return True

                return False
            finally:
                painter.end()

        def _paint_text_edit_viewport(self, viewport: Any, masked_text: str) -> bool:
            widget = self._owner
            painter = QtGui.QPainter(viewport)
            painter.setRenderHint(aa_hint, True)
            painter.setRenderHint(text_aa_hint, True)
            try:
                w_opt = QtWidgets.QStyleOption()
                w_opt.initFrom(widget)
                vp_opt = QtWidgets.QStyleOption()
                vp_opt.initFrom(viewport)
                painter.fillRect(viewport.rect(), w_opt.palette.color(base_role))
                viewport.style().drawPrimitive(pe_widget, vp_opt, painter, viewport)

                doc = QtGui.QTextDocument()
                src_doc = widget.document()
                doc.setDefaultFont(widget.font())
                doc.setDocumentMargin(src_doc.documentMargin())
                doc.setTextWidth(max(1.0, float(viewport.width())))

                # Resolve active QSS/palette text color faithfully (dark & light themes)
                text_color = w_opt.palette.color(text_role)
                base_color = w_opt.palette.color(base_role)
                if abs(text_color.lightness() - base_color.lightness()) < 35:
                    text_color = w_opt.palette.color(window_text_role)
                doc.setDefaultStyleSheet(f"body, p, pre, span {{ color: {text_color.name()}; }}")

                if isinstance(widget, QtWidgets.QTextEdit) and not isinstance(widget, QtWidgets.QPlainTextEdit):
                    if not self._engine.has_widget_rule(widget) and self._engine.patterns:
                        masked_html = _apply_patterns(widget.toHtml(), self._engine.patterns)
                        doc.setHtml(masked_html)
                    else:
                        doc.setPlainText(masked_text)
                else:
                    doc.setPlainText(masked_text)

                hbar = widget.horizontalScrollBar()
                vbar = widget.verticalScrollBar()
                dx = -float(hbar.value()) if hbar is not None else 0.0
                dy = -float(vbar.value()) if vbar is not None else 0.0

                paint_ctx = QtGui.QAbstractTextDocumentLayout.PaintContext()
                paint_ctx.palette = w_opt.palette
                paint_ctx.palette.setColor(text_role, text_color)
                paint_ctx.clip = QtCore.QRectF(-dx, -dy, viewport.width(), viewport.height())

                painter.save()
                painter.setClipRect(viewport.rect())
                painter.translate(dx, dy)
                doc.documentLayout().draw(painter, paint_ctx)
                painter.restore()
                return True
            finally:
                painter.end()

    return _VisualMaskFilter


def _build_redacting_delegate_class() -> type:
    """Lazily constructs the QStyledItemDelegate subclass for item views."""
    QtWidgets = qt_compat.QtWidgets

    class _RedactingItemDelegate(QtWidgets.QStyledItemDelegate):
        def __init__(self, engine: VisualRedactionEngine, view: Any, prev_delegate: Any) -> None:
            super().__init__(view)
            self._engine = engine
            self._prev_delegate = prev_delegate

        def initStyleOption(self, option: Any, index: Any) -> None:  # noqa: N802
            super().initStyleOption(option, index)
            if self._engine.active and option.text:
                option.text = self._engine.transform_display_text(str(option.text))

    return _RedactingItemDelegate


class VisualRedactionEngine:
    """
    Pure paint-time visual placeholder engine + leak guardrail.
    Never mutates underlying Qt widget texts or item models.
    """

    def __init__(self) -> None:
        self.active: bool = True
        self._widget_rules: dict[int, WidgetMaskRule] = {}
        self.patterns: list[PatternRule] = []
        self._forbidden: list[ForbiddenRule] = []
        # Installed filters: widget_id -> (target_qobject_filtered, filter_obj, owner_widget)
        self._installed_filters: dict[int, tuple[Any, Any, Any]] = {}
        # Installed item delegates: view_id -> (view, prev_delegate, new_delegate)
        self._installed_delegates: dict[int, tuple[Any, Any, Any]] = {}
        self._filter_cls: type | None = None
        self._delegate_cls: type | None = None

    def _ensure_qt_classes(self) -> None:
        if self._filter_cls is None:
            self._filter_cls = _build_paint_filter_class()
        if self._delegate_cls is None:
            self._delegate_cls = _build_redacting_delegate_class()

    def has_widget_rule(self, widget: Any) -> bool:
        return id(widget) in self._widget_rules

    def redact_widget(self, widget: Any, placeholder: str, *, progressive: bool = False) -> None:
        """Visually masks `widget` with `placeholder` without altering its real internal text."""
        if not _is_supported_text_widget(widget):
            raise TypeError(
                f"Widget {type(widget).__name__} is not a supported text widget for placeholder redaction."
            )
        self._ensure_qt_classes()
        self._widget_rules[id(widget)] = WidgetMaskRule(
            widget=widget,
            placeholder=str(placeholder),
            progressive=bool(progressive),
        )
        self._attach_filter(widget)
        self._repaint_widget(widget)

    def unredact_widget(self, widget: Any) -> None:
        """Removes an explicit placeholder rule from `widget`."""
        wid = id(widget)
        self._widget_rules.pop(wid, None)
        # If no pattern matches it anymore, detach its filter too
        raw = _get_raw_widget_text(widget)
        if raw is None or _apply_patterns(raw, self.patterns) == raw:
            self._detach_filter(wid)
        self._repaint_widget(widget)

    def redact_pattern(self, pattern: str, replacement: str, *, flags: int = 0) -> None:
        """Adds a regex substitution rule applied visually across widgets and item views."""
        compiled = re.compile(pattern, flags)
        self.patterns.append(PatternRule(pattern=compiled, replacement=str(replacement)))

    def forbid_text(self, needles: Iterable[str], *, regex: bool = False) -> None:
        """Registers strings/patterns that must NEVER appear in rendered visible UI text."""
        for needle in needles:
            text = str(needle)
            if not text:
                continue
            compiled = re.compile(text) if regex else None
            self._forbidden.append(ForbiddenRule(raw=text, regex=compiled))

    def transform_display_text(self, text: str) -> str:
        """Applies active regex rules to a display string (used by item delegates & leak checks)."""
        return _apply_patterns(text, self.patterns)

    def effective_text(self, widget: Any) -> str | None:
        """Computes the exact text that will be rendered on screen for `widget`."""
        raw = _get_raw_widget_text(widget)
        if raw is None:
            return None
        rule = self._widget_rules.get(id(widget))
        return _compute_masked_text(raw, rule, self.patterns)

    def _attach_filter(self, widget: Any) -> None:
        wid = id(widget)
        if wid in self._installed_filters:
            return
        self._ensure_qt_classes()
        QtWidgets = qt_compat.QtWidgets
        is_viewport = isinstance(widget, (QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit))
        target = widget.viewport() if is_viewport else widget
        filt = self._filter_cls(self, widget, is_viewport=is_viewport)  # type: ignore[misc]
        target.installEventFilter(filt)
        self._installed_filters[wid] = (target, filt, widget)

    def _detach_filter(self, wid: int) -> None:
        entry = self._installed_filters.pop(wid, None)
        if entry is None:
            return
        target, filt, _owner = entry
        if qt_compat.is_qobject_valid(target) and qt_compat.is_qobject_valid(filt):
            try:
                target.removeEventFilter(filt)
            except Exception:
                pass

    def _repaint_widget(self, widget: Any) -> None:
        if not qt_compat.is_qobject_valid(widget):
            return
        QtWidgets = qt_compat.QtWidgets
        if isinstance(widget, (QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit)):
            vp = widget.viewport()
            if vp is not None:
                vp.update()
        widget.update()

    def sync_tree(self, root: Any) -> None:
        """
        Walks `root` and attaches zero-mutation paint filters / item delegates to any
        widget or item view affected by active regex rules. Call before every UI grab.
        """
        if root is None or not qt_compat.is_qobject_valid(root):
            return
        if not self.patterns and not self._widget_rules:
            return

        self._ensure_qt_classes()
        QtWidgets = qt_compat.QtWidgets
        widgets = [root, *root.findChildren(QtWidgets.QWidget)]

        for w in widgets:
            if not qt_compat.is_qobject_valid(w):
                continue
            if self.patterns and isinstance(w, QtWidgets.QAbstractItemView):
                vid = id(w)
                if vid not in self._installed_delegates:
                    prev_del = w.itemDelegate()
                    new_del = self._delegate_cls(self, w, prev_del)  # type: ignore[misc]
                    w.setItemDelegate(new_del)
                    self._installed_delegates[vid] = (w, prev_del, new_del)
                    vp = w.viewport()
                    if vp is not None:
                        vp.update()
            elif self.patterns and _is_supported_text_widget(w):
                raw = _get_raw_widget_text(w)
                if raw is not None and _apply_patterns(raw, self.patterns) != raw:
                    if id(w) not in self._installed_filters:
                        self._attach_filter(w)
                        self._repaint_widget(w)

        # Ensure explicitly masked widgets trigger fresh repaints if text changed underneath
        for rule in list(self._widget_rules.values()):
            if qt_compat.is_qobject_valid(rule.widget):
                self._repaint_widget(rule.widget)

    def check_leaks(self, root: Any) -> None:
        """
        Scans effective rendered display text across all visible widgets, item-view cells,
        and window title. Raises `RedactionError` immediately if any `forbid_text()` rule matches.
        """
        if not self._forbidden or root is None or not qt_compat.is_qobject_valid(root):
            return

        self.sync_tree(root)
        QtCore = qt_compat.QtCore
        QtWidgets = qt_compat.QtWidgets
        display_role = qt_compat.qt_enum(QtCore.Qt, "ItemDataRole", "DisplayRole")

        # 1. Check root window title
        title = str(root.windowTitle() or "")
        if title:
            self._assert_clean(title, source="windowTitle")

        # 2. Check all visible descendant widgets
        widgets = [root, *root.findChildren(QtWidgets.QWidget)]
        for w in widgets:
            if not qt_compat.is_qobject_valid(w) or not w.isVisible():
                continue

            label = f"{type(w).__name__}(objectName='{w.objectName()}')"
            eff = self.effective_text(w)
            if eff is not None:
                self._assert_clean(eff, source=label)

            if isinstance(w, QtWidgets.QAbstractItemView):
                model = w.model()
                if model is not None:
                    root_idx = w.rootIndex() if hasattr(w, "rootIndex") else QtCore.QModelIndex()
                    fs_model_cls = getattr(qt_compat.QtGui, "QFileSystemModel", None) or getattr(
                        QtWidgets, "QFileSystemModel", None
                    )
                    if fs_model_cls is not None and isinstance(model, fs_model_cls) and not root_idx.isValid():
                        continue
                    self._check_model_cells(
                        model, root_idx, display_role, label, view=w, depth=0
                    )

    def _check_model_cells(
        self,
        model: Any,
        parent: Any,
        display_role: Any,
        source_prefix: str,
        *,
        view: Any | None = None,
        depth: int,
        max_rows: int = 250,
        max_cols: int = 30,
        max_depth: int = 4,
    ) -> None:
        if depth > max_depth:
            return
        QtCore = qt_compat.QtCore
        QtWidgets = qt_compat.QtWidgets
        is_list_model = isinstance(model, QtCore.QAbstractListModel)
        is_flat_model = is_list_model or isinstance(model, QtCore.QAbstractTableModel)
        is_tree_view = view is not None and isinstance(view, QtWidgets.QTreeView)
        rows = min(int(model.rowCount(parent)), max_rows)
        cols = 1 if is_list_model else min(int(model.columnCount(parent)), max_cols)
        for r in range(rows):
            for c in range(cols):
                idx = model.index(r, c, parent)
                if not idx.isValid():
                    continue
                val = model.data(idx, display_role)
                if val is not None:
                    eff = self.transform_display_text(str(val))
                    self._assert_clean(eff, source=f"{source_prefix}[row={r},col={c}]")
                if c == 0 and not is_flat_model:
                    # Only descend into expanded tree nodes (collapsed children are not rendered
                    # and calling rowCount on collapsed QFileSystemModel nodes triggers OS disk scans).
                    if is_tree_view and not view.isExpanded(idx):
                        continue
                    if int(model.rowCount(idx)) > 0:
                        self._check_model_cells(
                            model, idx, display_role, source_prefix, view=view, depth=depth + 1
                        )

    def _assert_clean(self, effective_text: str, *, source: str) -> None:
        for idx, rule in enumerate(self._forbidden):
            matched = (
                bool(rule.regex.search(effective_text))
                if rule.regex is not None
                else (rule.raw in effective_text)
            )
            if matched:
                rule_hint = f"regex#{idx}" if rule.regex is not None else f"rule#{idx} (len={len(rule.raw)})"
                raise RedactionError(
                    f"Redaction leak detected in {source}: rendered text matched forbidden {rule_hint}. "
                    "Add a matching `ctx.redact(...)` or `ctx.redact_pattern(...)` rule."
                )

    def restore_all(self) -> None:
        """Detaches all temporary paint filters and item delegates cleanly."""
        for wid in list(self._installed_filters):
            self._detach_filter(wid)

        for vid in list(self._installed_delegates):
            view, prev_del, _new_del = self._installed_delegates.pop(vid)
            if qt_compat.is_qobject_valid(view):
                try:
                    view.setItemDelegate(prev_del)
                    vp = view.viewport()
                    if vp is not None:
                        vp.update()
                except Exception:
                    pass

        self._widget_rules.clear()
        self.patterns.clear()
        self._forbidden.clear()
