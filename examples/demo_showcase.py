"""
Self-contained generic showcase example demonstrating all qt-docvid v0.1 features:
- Theme switching (`@theme_applier`)
- Zero-mutation visual placeholder redaction (`ctx.redact(..., progressive=True)` + `ctx.redact_pattern(...)`)
  where the app's backend logic still validates the REAL underlying secret token!
- Fail-fast leak guardrail (`ctx.forbid_text(...)`)
- Selective blur on distracting sidebar (`with ctx.blur(...)`)
- Protagonist spotlight focus + zoom + highlight (`with ctx.focus(...)`, `with ctx.highlight(...)`)
- Organic curved cursor, click ripple, deterministic typing cadence, keystroke HUD
- Smart Fast-Forward / Time Distillation (`with ctx.fast_forward(...)`) compressing a slow async job
- Multi-scene `@storyboard` stitching with FFmpeg crossfade

Run from the repository root:
    qt-docvid --scenes examples/demo_showcase.py record --offscreen --theme dark \\
        --format mp4,gif --export-track --gallery --output-dir .demo_out
"""
from __future__ import annotations

from qt_docvid import VideoContext, qt_compat, scene, storyboard, theme_applier


@theme_applier
def apply_console_theme(app, theme: str) -> None:
    if theme == "dark":
        app.setStyleSheet(
            """
            QWidget { background: #0f172a; color: #e2e8f0; font-family: "Segoe UI", Arial; font-size: 13px; }
            QFrame#card, QFrame#sidebar { background: #1e293b; border: 1px solid #334155; border-radius: 10px; }
            QLineEdit, QPlainTextEdit {
                background: #0f172a; color: #f8fafc; border: 1px solid #475569;
                border-radius: 6px; padding: 7px 10px;
            }
            QPushButton {
                background: #0284c7; color: #ffffff; border: none;
                border-radius: 7px; padding: 8px 16px; font-weight: 600;
            }
            QPushButton:hover { background: #0369a1; }
            QProgressBar {
                background: #0f172a; border: 1px solid #334155; border-radius: 6px;
                text-align: center; color: #f8fafc; min-height: 20px;
            }
            QProgressBar::chunk { background: #38bdf8; border-radius: 5px; }
            QTableWidget {
                background: #0f172a; alternate-background-color: #162033;
                gridline-color: #334155; border: 1px solid #334155; border-radius: 8px;
            }
            QHeaderView::section {
                background: #1e293b; color: #94a3b8; padding: 6px 10px;
                border: none; border-bottom: 1px solid #334155; font-weight: 600;
            }
            QLabel#status_badge {
                background: #1e293b; color: #94a3b8; border: 1px solid #475569;
                border-radius: 12px; padding: 5px 12px; font-weight: 700;
            }
            """
        )
    else:
        app.setStyleSheet(
            """
            QWidget { background: #f8fafc; color: #0f172a; font-family: "Segoe UI", Arial; font-size: 13px; }
            QFrame#card, QFrame#sidebar { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 10px; }
            QLineEdit, QPlainTextEdit {
                background: #f8fafc; color: #0f172a; border: 1px solid #cbd5e1;
                border-radius: 6px; padding: 7px 10px;
            }
            QPushButton {
                background: #2563eb; color: #ffffff; border: none;
                border-radius: 7px; padding: 8px 16px; font-weight: 600;
            }
            QProgressBar {
                background: #e2e8f0; border: 1px solid #cbd5e1; border-radius: 6px;
                text-align: center; color: #0f172a; min-height: 20px;
            }
            QProgressBar::chunk { background: #2563eb; border-radius: 5px; }
            QTableWidget {
                background: #ffffff; alternate-background-color: #f1f5f9;
                gridline-color: #e2e8f0; border: 1px solid #cbd5e1; border-radius: 8px;
            }
            QHeaderView::section {
                background: #f1f5f9; color: #475569; padding: 6px 10px;
                border: none; border-bottom: 1px solid #cbd5e1; font-weight: 600;
            }
            QLabel#status_badge {
                background: #e2e8f0; color: #334155; border: 1px solid #cbd5e1;
                border-radius: 12px; padding: 5px 12px; font-weight: 700;
            }
            """
        )


def _build_deploy_console():
    QtCore = qt_compat.QtCore
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    win.setWindowTitle("Cloud Deploy Console")
    outer = QtWidgets.QVBoxLayout(win)
    outer.setContentsMargins(20, 18, 20, 18)
    outer.setSpacing(14)

    # Top header bar
    header = QtWidgets.QHBoxLayout()
    title = QtWidgets.QLabel("Cloud Deploy Console")
    title.setStyleSheet("font-size: 19px; font-weight: 700;")
    workspace_lbl = QtWidgets.QLabel(r"Workspace: C:\Users\alice\private\deploy")
    workspace_lbl.setObjectName("workspace_path_label")
    workspace_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
    status_badge = QtWidgets.QLabel("IDLE")
    status_badge.setObjectName("status_badge")
    header.addWidget(title)
    header.addSpacing(12)
    header.addWidget(workspace_lbl)
    header.addStretch(1)
    header.addWidget(status_badge)
    outer.addLayout(header)

    # Main 2-column body
    body = QtWidgets.QHBoxLayout()
    body.setSpacing(16)

    # Left: Main Deploy Card (protagonist)
    card = QtWidgets.QFrame()
    card.setObjectName("card")
    card_lay = QtWidgets.QVBoxLayout(card)
    card_lay.setContentsMargins(18, 16, 18, 16)
    card_lay.setSpacing(12)

    card_title = QtWidgets.QLabel("Production Release Pipeline")
    card_title.setStyleSheet("font-size: 15px; font-weight: 700;")
    card_lay.addWidget(card_title)

    form = QtWidgets.QFormLayout()
    form.setSpacing(10)

    endpoint_edit = QtWidgets.QLineEdit("https://10.42.8.19:8443/v2/releases")
    endpoint_edit.setObjectName("endpoint_input")
    token_edit = QtWidgets.QLineEdit()
    token_edit.setObjectName("token_input")
    token_edit.setPlaceholderText("Enter live deploy token...")

    form.addRow("Cluster Endpoint:", endpoint_edit)
    form.addRow("API Token:", token_edit)
    card_lay.addLayout(form)

    progress = QtWidgets.QProgressBar()
    progress.setObjectName("deploy_progress")
    progress.setRange(0, 100)
    progress.setValue(0)
    progress.setFormat("Ready")
    card_lay.addWidget(progress)

    btn_row = QtWidgets.QHBoxLayout()
    deploy_btn = QtWidgets.QPushButton("Deploy Release")
    deploy_btn.setObjectName("deploy_btn")
    btn_row.addStretch(1)
    btn_row.addWidget(deploy_btn)
    card_lay.addLayout(btn_row)
    card_lay.addStretch(1)

    # Right: Distracting Activity Log sidebar (will be selectively blurred!)
    sidebar = QtWidgets.QFrame()
    sidebar.setObjectName("sidebar")
    sidebar.setMinimumWidth(340)
    sb_lay = QtWidgets.QVBoxLayout(sidebar)
    sb_lay.setContentsMargins(14, 14, 14, 14)
    sb_lay.setSpacing(8)
    sb_title = QtWidgets.QLabel("Background Telemetry Stream")
    sb_title.setStyleSheet("font-weight: 700; color: #94a3b8;")
    log_box = QtWidgets.QPlainTextEdit(
        "[09:41:02] heartbeat ok (node-a)\n"
        "[09:41:05] metrics flush: 142 samples\n"
        "[09:41:09] cache sync: 98.4% hit rate\n"
        "[09:41:12] operator=alice.real@corp.internal\n"
        "[09:41:15] idle worker pool: 4 ready\n"
    )
    log_box.setObjectName("activity_log")
    log_box.setReadOnly(True)
    sb_lay.addWidget(sb_title)
    sb_lay.addWidget(log_box)

    body.addWidget(card, 3)
    body.addWidget(sidebar, 2)
    outer.addLayout(body, 1)

    # Simulated slow multi-stage async deploy that validates the REAL underlying token!
    state = {"done": False, "step": 0}
    timer = QtCore.QTimer(win)

    def _tick():
        state["step"] += 1
        step = state["step"]
        # First 8 ticks (~800ms) remain visually idle to showcase idle-skip distillation!
        if step <= 8:
            return
        pct = min(100, (step - 8) * 10)
        progress.setValue(pct)
        if pct < 40:
            progress.setFormat(f"Building container image ({pct}%)")
        elif pct < 80:
            progress.setFormat(f"Verifying cryptographic signature ({pct}%)")
        elif pct < 100:
            progress.setFormat(f"Rolling out edge replicas ({pct}%)")
        else:
            progress.setFormat("Release v2.4.0 live (100%)")
            status_badge.setText("DEPLOYED")
            status_badge.setStyleSheet(
                "background: #064e3b; color: #6ee7b7; border: 1px solid #10b981; "
                "border-radius: 12px; padding: 5px 12px; font-weight: 700;"
            )
            log_box.appendPlainText("[09:42:01] release v2.4.0 promoted successfully")
            state["done"] = True
            timer.stop()

    timer.timeout.connect(_tick)

    def _start_deploy():
        # Proof of zero-mutation redaction: real app reads the REAL token underneath!
        if token_edit.text() != "sk-live-secret-9981":
            status_badge.setText("AUTH FAILED")
            return
        status_badge.setText("DEPLOYING")
        status_badge.setStyleSheet(
            "background: #1e3a8a; color: #93c5fd; border: 1px solid #3b82f6; "
            "border-radius: 12px; padding: 5px 12px; font-weight: 700;"
        )
        progress.setFormat("Connecting to cluster...")
        state["done"] = False
        state["step"] = 0
        timer.start(90)

    deploy_btn.clicked.connect(_start_deploy)
    win._deploy_state = state  # type: ignore[attr-defined]
    win._deploy_timer = timer  # type: ignore[attr-defined]
    return win


def _build_audit_table():
    QtWidgets = qt_compat.QtWidgets

    win = QtWidgets.QWidget()
    win.setWindowTitle("Release Audit Log")
    lay = QtWidgets.QVBoxLayout(win)
    lay.setContentsMargins(20, 18, 20, 18)
    lay.setSpacing(12)

    title = QtWidgets.QLabel("Deployment Audit Trail")
    title.setStyleSheet("font-size: 18px; font-weight: 700;")
    lay.addWidget(title)

    table = QtWidgets.QTableWidget(4, 4)
    table.setObjectName("audit_table")
    table.setHorizontalHeaderLabels(["Release", "Operator", "Source Path", "Cluster"])
    table.setAlternatingRowColors(True)
    rows = [
        ("v2.4.0", "alice.real@corp.internal", r"C:\Users\alice\private\deploy", "10.42.8.19"),
        ("v2.3.9", "bob.ops@corp.internal", r"C:\Users\alice\private\deploy", "10.42.8.19"),
        ("v2.3.8", "alice.real@corp.internal", r"C:\Users\alice\private\hotfix", "10.42.8.20"),
        ("v2.3.7", "ci-bot@corp.internal", r"C:\Users\alice\private\deploy", "10.42.8.19"),
    ]
    for r, row_vals in enumerate(rows):
        for c, val in enumerate(row_vals):
            table.setItem(r, c, QtWidgets.QTableWidgetItem(val))
    table.horizontalHeader().setStretchLastSection(True)
    table.resizeColumnsToContents()
    table.setColumnWidth(1, 210)
    table.setColumnWidth(2, 240)
    lay.addWidget(table, 1)
    return win


@scene("deploy_flow", size=(1080, 640), canvas_size=(1280, 720), fps=30, themes=["dark", "light"])
def record_deploy_flow(ctx: VideoContext):
    # Global zero-mutation regex masks + fail-fast leak guardrail
    ctx.redact_pattern(r"C:\\Users\\alice\\private\\[a-zA-Z0-9_-]+", "~/workspace/cloud-demo")
    ctx.redact_pattern(r"10\.42\.8\.\d+", "cluster.demo.local")
    ctx.redact_pattern(r"[a-zA-Z0-9._%+-]+@corp\.internal", "engineer@example.com")
    ctx.forbid_text(["sk-live-secret", "alice.real", r"C:\Users\alice", "10.42.8.19"])

    win = _build_deploy_console()
    ctx.mount(win)

    # Zero-mutation progressive placeholder on API token input:
    # app receives "sk-live-secret-9981" underneath while screen displays "sk-demo-token-9f2a"!
    token_input = ctx.find("token_input")
    ctx.redact(token_input, "sk-demo-token-9f2a", progressive=True)

    ctx.title_card(
        "Automated Qt Showcase Videos",
        subtitle="Zero-Mutation Placeholder Masking · Smooth Focus · Smart Fast-Forward",
        badge="qt-docvid",
        duration_ms=1100,
    )
    ctx.hold(350)

    # Selectively blur the noisy telemetry sidebar while focusing on the main deploy card
    with ctx.blur("sidebar", radius=11.0):
        with ctx.focus(
            "card",
            zoom=1.32,
            dim=0.42,
            caption="Real token typed underneath — clean placeholder rendered on screen",
        ):
            ctx.type_text(token_input, "sk-live-secret-9981", cps=20.0)
            ctx.click("deploy_btn", hold_after_ms=120)

        # Compress the slow async deployment (including idle connecting wait) into 0.9s with >> pill
        with ctx.fast_forward(
            target_duration_ms=900,
            skip_idle=True,
            max_idle_ms=180,
            badge="Deploying",
        ):
            ctx.wait_until(lambda: bool(win._deploy_state["done"]), timeout_ms=8000, record=True)

    # Celebrate completion with highlight glow on status badge
    with ctx.highlight("status_badge", color="#10B981"):
        with ctx.caption("Real backend validation succeeded — zero sensitive data leaked"):
            ctx.press_key(win, "Return", label="Deploy Verified", show_hud=True, hud_ms=700)
            ctx.hold(650)

    yield win
    win._deploy_timer.stop()


@scene("audit_table", size=(1080, 640), canvas_size=(1280, 720), fps=30, themes=["dark", "light"])
def record_audit_table(ctx: VideoContext):
    ctx.redact_pattern(r"C:\\Users\\alice\\private\\[a-zA-Z0-9_-]+", "~/workspace/cloud-demo")
    ctx.redact_pattern(r"10\.42\.8\.\d+", "cluster.demo.local")
    ctx.redact_pattern(r"[a-zA-Z0-9._%+-]+@corp\.internal", "engineer@example.com")
    ctx.forbid_text(["alice.real", r"C:\Users\alice", "10.42.8.19"])

    win = _build_audit_table()
    ctx.mount(win)
    ctx.hold(400)

    with ctx.focus(
        "audit_table",
        zoom=1.28,
        dim=0.35,
        caption="Item views masked via QStyledItemDelegate — underlying model stays untouched",
    ):
        ctx.move_to("audit_table", offset=(0.35, 0.35), duration_ms=420)
        ctx.hold(850)

    ctx.outro_card(
        "qt-docvid",
        subtitle="Deterministic Showcase Videos for PySide6 & PyQt6",
        badge="MIT Open Source",
        duration_ms=1000,
    )
    yield win


storyboard(
    "full_showcase",
    scenes=["deploy_flow", "audit_table"],
    transition="crossfade",
    transition_ms=400,
    themes=["dark", "light"],
)
