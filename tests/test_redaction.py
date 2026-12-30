"""Offscreen Qt tests verifying zero-mutation paint-time visual placeholder redaction & leak guardrail."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from qt_docvid import qt_compat
from qt_docvid.compositor import grab_widget_hidpi
from qt_docvid.redaction import RedactionError, VisualRedactionEngine


@pytest.fixture(scope="module")
def qapp():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if os.name == "nt" and "QT_QPA_FONTDIR" not in os.environ:
        win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        if win_fonts.is_dir():
            os.environ["QT_QPA_FONTDIR"] = str(win_fonts)
    qt_compat.ensure_qt_loaded()
    app = qt_compat.QtWidgets.QApplication.instance()
    if app is None:
        app = qt_compat.QtWidgets.QApplication(["qt-docvid-tests"])
    return app


def test_zero_mutation_widget_mask_preserves_real_value_and_changes_pixels(qapp):
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(win)
    line = QtWidgets.QLineEdit("sk-live-secret-123456")
    line.setObjectName("secret_input")
    lbl = QtWidgets.QLabel(r"Path: C:\Users\alice\private\repo")
    lbl.setObjectName("path_label")
    text_edit = QtWidgets.QPlainTextEdit("Connected to 10.99.4.21 as alice.real@corp.internal")
    text_edit.setObjectName("notes_edit")
    lay.addWidget(line)
    lay.addWidget(lbl)
    lay.addWidget(text_edit)
    win.resize(460, 220)
    win.show()
    qapp.processEvents()

    before_bytes = qt_compat.qimage_to_rgba_bytes(grab_widget_hidpi(win, capture_scale=1.0))

    engine = VisualRedactionEngine()
    engine.redact_widget(line, "sk-demo-placeholder")
    engine.redact_pattern(r"C:\\Users\\alice\\private\\repo", "~/workspace/demo")
    engine.redact_pattern(r"10\.99\.4\.21", "node.demo.local")
    engine.redact_pattern(r"alice\.real@corp\.internal", "demo@example.com")
    engine.sync_tree(win)
    qapp.processEvents()

    # CRITICAL INVARIANT: underlying widget text is NEVER mutated!
    assert line.text() == "sk-live-secret-123456"
    assert lbl.text() == r"Path: C:\Users\alice\private\repo"
    assert "10.99.4.21" in text_edit.toPlainText()

    # Effective display text reflects the placeholders
    assert engine.effective_text(line) == "sk-demo-placeholder"
    assert engine.effective_text(lbl) == "Path: ~/workspace/demo"
    assert engine.effective_text(text_edit) == "Connected to node.demo.local as demo@example.com"

    # Rendered pixels actually changed cleanly at paint time
    after_bytes = qt_compat.qimage_to_rgba_bytes(grab_widget_hidpi(win, capture_scale=1.0))
    assert after_bytes != before_bytes

    # Leak guardrail passes because effective rendered text has no forbidden tokens
    engine.forbid_text(["sk-live-secret", r"C:\Users\alice", "10.99.4.21", "alice.real"])
    engine.check_leaks(win)

    # Restoring detaches filters and restores original visual output
    engine.restore_all()
    qapp.processEvents()
    restored_bytes = qt_compat.qimage_to_rgba_bytes(grab_widget_hidpi(win, capture_scale=1.0))
    assert restored_bytes == before_bytes
    win.close()


def test_progressive_typing_placeholder_keeps_real_text_intact(qapp):
    QtWidgets = qt_compat.QtWidgets

    line = QtWidgets.QLineEdit()
    line.resize(260, 36)
    line.show()
    qapp.processEvents()

    engine = VisualRedactionEngine()
    engine.redact_widget(line, "demo-placeholder", progressive=True)

    assert engine.effective_text(line) == ""
    qt_compat.QtTest.QTest.keyClicks(line, "real")
    qapp.processEvents()

    assert line.text() == "real"
    assert engine.effective_text(line) == "demo"

    qt_compat.QtTest.QTest.keyClicks(line, "-secret-key-99999999")
    qapp.processEvents()
    assert line.text() == "real-secret-key-99999999"
    assert engine.effective_text(line) == "demo-placeholder"

    engine.restore_all()
    line.close()


def test_item_view_delegate_redaction_and_leak_guardrail_failure(qapp):
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(win)
    table = QtWidgets.QTableWidget(2, 2)
    table.setObjectName("audit_tbl")
    table.setItem(0, 0, QtWidgets.QTableWidgetItem("alice.real@corp.internal"))
    table.setItem(0, 1, QtWidgets.QTableWidgetItem("TOP_SECRET_LEAK"))
    table.setItem(1, 0, QtWidgets.QTableWidgetItem("bob@corp.internal"))
    table.setItem(1, 1, QtWidgets.QTableWidgetItem("ok"))
    lay.addWidget(table)
    win.resize(420, 180)
    win.show()
    qapp.processEvents()

    raw_bytes = qt_compat.qimage_to_rgba_bytes(grab_widget_hidpi(win, capture_scale=1.0))

    engine = VisualRedactionEngine()
    engine.redact_pattern(r"[a-zA-Z0-9._%+-]+@corp\.internal", "user@example.com")
    engine.sync_tree(win)
    qapp.processEvents()

    # Underlying Qt model item is untouched!
    assert table.item(0, 0).text() == "alice.real@corp.internal"
    masked_bytes = qt_compat.qimage_to_rgba_bytes(grab_widget_hidpi(win, capture_scale=1.0))
    assert masked_bytes != raw_bytes

    # Email is properly masked -> guardrail passes for email
    engine.forbid_text(["alice.real@corp.internal"])
    engine.check_leaks(win)

    # Unmasked cell containing TOP_SECRET_LEAK MUST raise RedactionError
    engine.forbid_text(["TOP_SECRET_LEAK"])
    with pytest.raises(RedactionError, match="audit_tbl"):
        engine.check_leaks(win)

    engine.restore_all()
    win.close()


def test_list_widget_and_tree_widget_redaction_check_leaks(qapp):
    """Covers QAbstractListModel (private columnCount in PySide6) and hierarchical QTreeWidget."""
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(win)
    lst = QtWidgets.QListWidget()
    lst.setObjectName("secret_list")
    lst.addItem("alice.real@corp.internal")
    tree = QtWidgets.QTreeWidget()
    tree.setObjectName("secret_tree")
    tree.setHeaderLabels(["Node"])
    root_item = QtWidgets.QTreeWidgetItem(["root"])
    root_item.addChild(QtWidgets.QTreeWidgetItem(["bob.real@corp.internal"]))
    tree.addTopLevelItem(root_item)
    tree.expandAll()
    lay.addWidget(lst)
    lay.addWidget(tree)
    win.resize(400, 180)
    win.show()
    qapp.processEvents()

    engine = VisualRedactionEngine()
    engine.redact_pattern(r"[a-zA-Z0-9._%+-]+@corp\.internal", "user@example.com")
    engine.forbid_text(["alice.real", "bob.real"])
    engine.check_leaks(win)
    assert lst.item(0).text() == "alice.real@corp.internal"
    assert root_item.child(0).text(0) == "bob.real@corp.internal"

    engine.restore_all()
    win.close()
