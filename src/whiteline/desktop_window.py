"""Qt presentation and process lifecycle for Whiteline Desktop."""
from functools import partial
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QSettings, QSize, QThread, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QIcon, QPainter, QPalette, QPixmap, QTextCursor
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QHeaderView, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from . import desktop
from .cancellation import Cancellation, Cancelled


ASSETS = Path(__file__).with_name("assets")

STYLE = """
QMainWindow, QFrame#workspace { background: #141414; }
QWidget { color: #f0f0f0; font-size: 14px; }
QLabel#title { font-size: 28px; font-weight: 600; }
QLabel#section, QLabel#status { font-size: 14px; font-weight: 600; }
QLabel#muted { color: #b4b4b4; }
QFrame#panel { background: #1d1d1d; border: 1px solid #343434; border-radius: 12px; }
QPushButton, QSpinBox {
    background: #272727; border: 1px solid #464646; border-radius: 6px;
    min-height: 20px; padding: 6px 12px;
}
QSpinBox { padding-right: 30px; }
QSpinBox::up-button, QSpinBox::down-button {
    subcontrol-origin: border;
    width: 24px; height: 16px;
    background: #303030; border-left: 1px solid #464646;
}
QSpinBox::up-button {
    subcontrol-position: top right; margin: 1px 1px 0 0; border-top-right-radius: 5px;
}
QSpinBox::down-button {
    subcontrol-position: bottom right; margin: 0 1px 1px 0; border-bottom-right-radius: 5px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #454545; }
QSpinBox::up-button:pressed, QSpinBox::down-button:pressed { background: #555555; }
QSpinBox::up-arrow, QSpinBox::down-arrow { width: 10px; height: 7px; }
QSpinBox::up-arrow { image: url("__ASSETS__/chevron-up.svg"); }
QSpinBox::down-arrow { image: url("__ASSETS__/chevron-down.svg"); }
QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off { image: none; }
QPushButton:hover { background: #383838; }
QPushButton:pressed { background: #444444; }
QPushButton:focus, QSpinBox:focus, QPlainTextEdit:focus, QTableWidget:focus {
    border-color: #eeeeee;
}
QPushButton#primary { background: #f2f2f2; color: #171717; font-weight: 600; }
QPushButton#primary:hover { background: #ffffff; }
QPushButton#primary:pressed { background: #d5d5d5; }
QPushButton#primary:focus { border-color: #777777; }
QPushButton:disabled, QPushButton#primary:disabled, QSpinBox:disabled {
    color: #888888; background: #202020; border-color: #373737;
}
QPlainTextEdit, QTableWidget {
    background: #181818; border: 1px solid #343434; border-radius: 8px;
    selection-color: #141414; selection-background-color: #dddddd;
}
QPlainTextEdit { padding: 8px; }
QHeaderView::section { background: #262626; color: #d5d5d5; padding: 8px; border: none; }
QTableWidget { gridline-color: #333333; }
QProgressBar { background: #333333; border: 0; border-radius: 2px; }
QProgressBar::chunk { background: #e0e0e0; }
""".replace("__ASSETS__", ASSETS.as_posix())


def desktop_icon():
    renderer = QSvgRenderer(str(ASSETS / "logo-white.svg"))
    icon = QIcon()
    for size in (16, 24, 32, 40, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class Job(QThread):
    progress = Signal(str)

    def __init__(self, work, on_result, parent, cancellable):
        super().__init__(parent)
        self.work = work
        self.on_result = on_result
        self.cancellation = Cancellation() if cancellable else None
        self.cancelling = False
        self.cancelled = False
        self.result = None
        self.error = None

    def run(self):
        try:
            options = {"cancellation": self.cancellation} if self.cancellation is not None else {}
            self.result = self.work(progress=self.progress.emit, **options)
        except Cancelled:
            self.cancelled = True
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class Window(QMainWindow):
    def __init__(self, preferences=None):
        super().__init__()
        self.preferences = preferences if preferences is not None else QSettings("Whiteline", "Desktop")
        self.close_after_job = False
        self.model = None
        self.external_ready = False
        self.job = None
        self.endpoint = None
        self.health = None
        self.ready = False
        self.stopping = False
        self.timed_out = False
        self.setWindowTitle("Whiteline Desktop")
        self.resize(896, 680)
        self.setMinimumSize(800, 616)

        self.server = QProcess(self)
        self.server.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.server.readyReadStandardOutput.connect(self.read_server_output)
        self.server.finished.connect(self.server_finished)
        self.server.errorOccurred.connect(self.server_error)
        self.server.started.connect(self.poll_health)
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.poll = QTimer(self, interval=400)
        self.poll.timeout.connect(self.poll_health)
        self.startup = QTimer(self, interval=180000, singleShot=True)
        self.startup.timeout.connect(self.startup_timeout)
        self.shutdown = QTimer(self, interval=1500, singleShot=True)
        self.shutdown.timeout.connect(self.server.kill)

        root = QFrame(objectName="workspace")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)
        logo = self.windowIcon()
        mark = QLabel()
        mark.setPixmap(logo.pixmap(QSize(40, 40), self.devicePixelRatioF()))

        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(self.label("Whiteline Desktop", "title"))
        heading.addWidget(self.label("Local models with llama.cpp and Ollama", "muted"))
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(mark, alignment=Qt.AlignmentFlag.AlignVCenter)
        header.addLayout(heading, 1)
        layout.addLayout(header)

        panel = QFrame(objectName="panel")
        model_layout = QVBoxLayout(panel)
        model_layout.setContentsMargins(16, 16, 16, 16)
        model_layout.setSpacing(8)
        provider_row = QHBoxLayout()
        provider_row.addWidget(self.label("Provider", "section"))
        self.provider = QComboBox()
        self.provider.addItems(("llama.cpp", "Ollama"))
        provider_row.addWidget(self.provider)
        provider_row.addStretch()
        model_layout.addLayout(provider_row)
        model_layout.addWidget(self.label("Model", "section"))
        picker = QHBoxLayout()
        picker.setSpacing(8)
        self.model_name = self.label("No GGUF selected")
        self.model_name.setWordWrap(True)
        self.choose = self.button("Choose GGUF…", self.select_model)
        picker.addWidget(self.model_name, 1)
        picker.addWidget(self.choose)
        model_layout.addLayout(picker)
        self.ollama_model = QComboBox()
        self.ollama_model.setEditable(True)
        self.ollama_model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.ollama_model.setPlaceholderText("Choose an installed Ollama model")
        self.refresh_models = self.button("Refresh models", self.load_ollama_models)
        ollama_picker = QHBoxLayout()
        ollama_picker.addWidget(self.ollama_model, 1)
        ollama_picker.addWidget(self.refresh_models)
        model_layout.addLayout(ollama_picker)

        settings = QHBoxLayout()
        settings.setSpacing(8)
        self.context = QSpinBox(minimum=512, maximum=262144, singleStep=512, value=8192)
        self.port = QSpinBox(minimum=1024, maximum=65535, value=8080)
        context_label = self.label("&Context tokens", "muted")
        context_label.setBuddy(self.context)
        port_label = self.label("Local &port", "muted")
        port_label.setBuddy(self.port)
        settings.addWidget(context_label)
        settings.addWidget(self.context)
        settings.addSpacing(16)
        settings.addWidget(port_label)
        settings.addWidget(self.port)
        settings.addStretch()
        model_layout.addLayout(settings)
        layout.addWidget(panel)

        actions = QHBoxLayout()
        actions.setSpacing(24)
        self.check_button = self.button("Check setup", self.check)
        self.calibrate_button = self.button("Calibrate", self.calibrate)
        self.benchmark_button = self.button("Benchmark chat", self.compare)
        self.start_button = self.button("Start server", self.launch)
        self.start_button.setObjectName("primary")
        self.stop_button = self.button("Stop server", self.stop_work)
        self.open_button = self.button("Open browser", self.open_server)
        for title, buttons in (
            ("Measure", (self.check_button, self.calibrate_button, self.benchmark_button)),
            ("Local server", (self.start_button, self.stop_button, self.open_button)),
        ):
            group = QVBoxLayout()
            group.setSpacing(8)
            group.addWidget(self.label(title, "section"))
            controls = QHBoxLayout()
            controls.setSpacing(8)
            for button in buttons:
                controls.addWidget(button)
            controls.addStretch()
            group.addLayout(controls)
            actions.addLayout(group, 1)
        layout.addLayout(actions)

        self.status = self.label("Choose a GGUF to check setup or start a server", "status")
        self.status.setWordWrap(True)
        self.summary = self.label("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        feedback = QVBoxLayout()
        feedback.setSpacing(4)
        feedback.addWidget(self.status)
        feedback.addWidget(self.summary)
        layout.addLayout(feedback)
        self.progress_bar = QProgressBar(minimum=0, maximum=0, textVisible=False)
        self.progress_bar.setFixedHeight(4)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        self.results = QTableWidget(0, 6)
        self.results.setHorizontalHeaderLabels(("Configuration", "Tokens/s", "Vs default", "Decode range (t/s)", "First output (s)", "Total (s)"))
        self.results.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results.verticalHeader().hide()
        self.results.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 6):
            self.results.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.results.hide()
        layout.addWidget(self.results)
        layout.addWidget(self.label("Activity", "section"))
        self.activity = QPlainTextEdit(readOnly=True)
        self.activity.setAccessibleName("Activity log")
        self.activity.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.activity.document().setMaximumBlockCount(500)
        layout.addWidget(self.activity, 1)
        self.setCentralWidget(root)
        self.restore_settings()
        self.provider.currentTextChanged.connect(self.provider_changed)
        self.provider_changed(self.provider.currentText())
        self.provider.currentTextChanged.connect(lambda value: self.preferences.setValue("provider", value))
        self.ollama_model.currentTextChanged.connect(lambda value: self.preferences.setValue("ollama_model", value))
        self.context.valueChanged.connect(lambda value: self.preferences.setValue("context", value))
        self.port.valueChanged.connect(self.save_port)
        self.refresh_controls()

    def save_port(self, value):
        key = "ollama_port" if self.provider.currentText() == "Ollama" else "port"
        self.preferences.setValue(key, value)

    def provider_changed(self, provider):
        ollama = provider == "Ollama"
        self.model_name.setVisible(not ollama)
        self.choose.setVisible(not ollama)
        self.ollama_model.setVisible(ollama)
        self.refresh_models.setVisible(ollama)
        self.calibrate_button.setVisible(not ollama)
        self.check_button.setText("Check Ollama" if ollama else "Check setup")
        self.benchmark_button.setText("Benchmark model" if ollama else "Benchmark chat")
        self.start_button.setText("Connect Ollama" if ollama else "Start server")
        self.stop_button.setText("Disconnect" if ollama else "Stop server")
        self.open_button.setText("Open API" if ollama else "Open browser")
        self.port.setValue(self.preferences.value("ollama_port" if ollama else "port",
                                                  11434 if ollama else 8080, type=int))
        self.status.setText("Choose an installed Ollama model" if ollama else
                            "Choose a GGUF to check setup or start a server")
        self.refresh_controls()

    def selected_model(self):
        if self.provider.currentText() == "Ollama":
            return self.ollama_model.currentText().strip()
        return self.model

    def load_ollama_models(self):
        host = f"http://127.0.0.1:{self.port.value()}"
        self.start_job("Finding installed Ollama models…", partial(desktop.ollama_models, host),
                       self.populate_ollama_models)

    def populate_ollama_models(self, models):
        selected = self.ollama_model.currentText().strip()
        self.ollama_model.clear()
        self.ollama_model.addItems([item["name"] for item in models])
        if selected:
            self.ollama_model.setCurrentText(selected)
        count = len(models)
        self.show_result((f"Found {count} Ollama model(s)",
                          "Select an installed model or enter its exact Ollama name."))
        self.refresh_controls()

    def restore_settings(self):
        for key, control in (("context", self.context), ("port", self.port)):
            try:
                value = self.preferences.value(key, control.value(), type=int)
                if control.minimum() <= value <= control.maximum():
                    control.setValue(value)
            except (TypeError, ValueError, OverflowError):
                pass
        path = self.preferences.value("model", "", type=str)
        self.ollama_model.setCurrentText(self.preferences.value("ollama_model", "", type=str))
        self.provider.setCurrentText(self.preferences.value("provider", "llama.cpp", type=str))
        if path:
            if Path(path).is_file():
                self.set_model(path)
            else:
                self.status.setText("The last model is unavailable. Choose a local GGUF.")

    @staticmethod
    def label(text, name=""):
        label = QLabel(text, objectName=name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        return label

    @staticmethod
    def button(text, callback):
        button = QPushButton(text)
        button.clicked.connect(callback)
        return button

    def refresh_controls(self):
        serving = self.server.state() != QProcess.ProcessState.NotRunning or self.external_ready
        idle = self.job is None and not serving
        is_ollama = self.provider.currentText() == "Ollama"
        controls = (self.choose, self.provider, self.ollama_model, self.refresh_models, self.context, self.port)
        for control in controls:
            control.setEnabled(idle)
        has_model = bool(self.selected_model())
        for button in (self.check_button, self.benchmark_button, self.start_button):
            button.setEnabled(idle and has_model)
        self.calibrate_button.setEnabled(idle and self.model is not None and not is_ollama)
        if self.job is not None and self.job.cancellation is not None:
            self.stop_button.setText("Cancelling…" if self.job.cancelling else "Cancel")
            self.stop_button.setEnabled(not self.job.cancelling)
        else:
            self.stop_button.setText("Disconnect" if is_ollama else "Stop server")
            self.stop_button.setEnabled(serving and not self.stopping)
        self.open_button.setEnabled(serving and self.ready and not self.stopping)

    def select_model(self):
        directory = str(Path(self.model).parent) if self.model else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Choose a local model", directory, "GGUF models (*.gguf)")
        if path:
            self.set_model(path)

    def set_model(self, path):
        self.model = path
        self.preferences.setValue("model", path)
        self.results.hide()
        self.model_name.setText(Path(path).name)
        self.model_name.setToolTip(path)
        self.status.setText("Model selected")
        self.summary.clear()
        self.activity.clear()
        self.refresh_controls()

    def start_job(self, title, work, on_result, *, cancellable=False):
        self.status.setText(title)
        self.summary.clear()
        self.activity.clear()
        self.results.hide()
        self.progress_bar.show()
        self.job = Job(work, on_result, self, cancellable)
        self.job.progress.connect(self.show_progress)
        self.job.finished.connect(self.finish_job)
        self.refresh_controls()
        self.job.start()

    @Slot(str)
    def show_progress(self, message):
        self.activity.appendPlainText(message)
        if self.job is not None and not self.job.cancelling:
            self.summary.setText(message)

    def stop_work(self):
        if self.job is None:
            self.stop_server()
        elif self.job.cancellation is not None and not self.job.cancelling:
            self.job.cancelling = True
            self.status.setText("Cancelling operation…")
            self.summary.setText("Waiting for the runtime to stop.")
            self.job.cancellation.cancel()
            self.refresh_controls()

    @Slot()
    def finish_job(self):
        job, self.job = self.job, None
        self.progress_bar.hide()
        if job.cancelled:
            self.show_result(("Operation cancelled", ""))
        elif job.error is None:
            job.on_result(job.result)
        else:
            self.activity.appendPlainText(job.error)
            self.show_result(("Operation failed", job.error))
        job.deleteLater()
        self.refresh_controls()
        if self.close_after_job:
            QTimer.singleShot(0, self.close)

    def show_result(self, result):
        status, summary = result
        self.status.setText(status)
        self.summary.setText(summary)

    def check(self):
        if self.provider.currentText() == "Ollama":
            model = self.selected_model() or None
            host = f"http://127.0.0.1:{self.port.value()}"
            work = partial(desktop.check_ollama, model, host=host)
            self.start_job("Checking Ollama…", work, self.show_result)
        else:
            self.start_job("Checking local setup…", partial(desktop.check, self.model), self.show_result)

    def calibrate(self):
        self.start_job("Calibrating generation speed…", partial(desktop.calibrate, self.model),
                       self.show_result, cancellable=True)

    def compare(self):
        if self.provider.currentText() == "Ollama":
            model = self.selected_model()
            host = f"http://127.0.0.1:{self.port.value()}"
            work = partial(desktop.compare_ollama, model, self.context.value(), host=host)
            self.start_job("Benchmarking Ollama model…", work, self.show_benchmark, cancellable=True)
        else:
            work = partial(desktop.compare, self.model, self.context.value())
            self.start_job("Benchmarking chat…", work, self.show_benchmark, cancellable=True)

    def show_benchmark(self, report):
        title = ("Ollama benchmark complete" if self.provider.currentText() == "Ollama"
                 else "Chat benchmark complete")
        self.show_result((title, report["summary"]))
        rows = report["rows"]
        self.results.setRowCount(len(rows))
        for index, row in enumerate(rows):
            for column, value in enumerate(row):
                item = QTableWidgetItem(value)
                if column:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.results.setItem(index, column, item)
        self.results.setFixedHeight(
            self.results.horizontalHeader().sizeHint().height()
            + self.results.verticalHeader().length() + 2 * self.results.frameWidth() + 2
        )
        self.results.show()

    def launch(self):
        port = self.port.value()
        if self.provider.currentText() == "Ollama":
            model = self.selected_model()
            self.start_job("Connecting to Ollama…", partial(desktop.prepare_ollama, model, port),
                           self.connect_ollama)
        else:
            work = partial(desktop.prepare_server, self.model, self.context.value(), port)
            self.start_job("Preparing server…", work, partial(self.start_server, port))

    def connect_ollama(self, plan):
        self.endpoint = plan["host"]
        self.external_ready = True
        self.ready = True
        self.status.setText("Ollama service connected")
        self.summary.setText(f"Using {plan['model']} · {self.endpoint} · Ollama owns the server process")
        self.refresh_controls()

    def start_server(self, port, plan):
        self.endpoint = f"http://127.0.0.1:{port}"
        self.stopping = False
        self.timed_out = False
        self.ready = False
        self.status.setText("Loading model…")
        self.progress_bar.show()
        profile = plan.get("profile_status", {})
        state = profile.get("state")
        if state == "applied":
            config = profile["config"]
            device = "CPU" if config["device"] == "none" else config["device"]
            settings = f"{device} · {config['threads']} threads"
            if config["gpu_layers"]:
                settings += f" · {config['gpu_layers']} GPU layers"
            message = f"Saved calibration applied · {settings} · Flash Attention on"
        elif state == "stale":
            message = (f"Saved calibration not applied: {profile['reason']} "
                       "Using llama.cpp defaults. Stop the server, then calibrate again.")
        elif state == "unusable":
            message = (f"Saved calibration not applied: {profile['reason']} "
                       "Using llama.cpp defaults. Stop the server, then calibrate again.")
        elif state == "unavailable":
            message = "Could not check saved calibration. Using llama.cpp defaults."
        elif state == "missing":
            message = ("No saved profile matches this setup. Using llama.cpp defaults. "
                       "Stop the server, then calibrate to find settings.")
        else:
            reason = profile.get("reason")
            message = ("Saved profile not used; explicit launch settings are active."
                       if reason and reason.startswith("Explicit") else
                       "Saved profile not used; llama.cpp defaults are active.")
        self.summary.setText(f"{message}   ·   {self.endpoint}")
        program, *args = plan["argv"]
        self.startup.start()
        self.poll.start()
        self.server.start(program, args)

    def read_server_output(self):
        output = bytes(self.server.readAllStandardOutput()).decode("utf-8", errors="replace")
        cursor = self.activity.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(output)
        self.activity.setTextCursor(cursor)

    def poll_health(self):
        if self.health is not None or self.server.state() != QProcess.ProcessState.Running:
            return
        request = QNetworkRequest(QUrl(f"{self.endpoint}/health"))
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.ManualRedirectPolicy,
        )
        request.setTransferTimeout(1000)
        reply = self.network.get(request)
        self.health = reply
        reply.finished.connect(partial(self.health_finished, reply))

    def health_finished(self, reply):
        if reply is self.health:
            self.health = None
            if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200:
                self.ready = True
                self.poll.stop()
                self.startup.stop()
                self.progress_bar.hide()
                self.status.setText("Server ready")
                self.refresh_controls()
        reply.deleteLater()

    def stop_health(self):
        self.poll.stop()
        self.startup.stop()
        if self.health is not None:
            reply, self.health = self.health, None
            reply.abort()
        self.ready = False

    def startup_timeout(self):
        self.timed_out = True
        self.activity.appendPlainText("The server did not report readiness within 3 minutes.")
        self.stop_server()

    def stop_server(self):
        if self.provider.currentText() == "Ollama":
            self.external_ready = False
            self.ready = False
            self.endpoint = None
            self.status.setText("Disconnected from Ollama · the Ollama service remains running")
            self.summary.clear()
            self.refresh_controls()
            return
        self.stopping = True
        self.stop_health()
        self.status.setText("Stopping server…")
        self.shutdown.start()
        self.server.terminate()
        self.refresh_controls()

    def server_finished(self, code, exit_status):
        self.read_server_output()
        self.stop_health()
        self.shutdown.stop()
        self.progress_bar.hide()
        if self.timed_out:
            status = "Server startup timed out. See Activity for details."
        elif self.stopping:
            status = "Server stopped"
        else:
            status = f"Server exited (code {code}). See Activity for details."
        self.show_result((status, ""))
        self.refresh_controls()

    def server_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.stop_health()
            self.shutdown.stop()
            self.progress_bar.hide()
            self.show_result(("Could not start llama-server", self.server.errorString()))
            self.refresh_controls()

    def open_server(self):
        if self.ready:
            url = self.endpoint + "/api/tags" if self.provider.currentText() == "Ollama" else self.endpoint
            QDesktopServices.openUrl(QUrl(url))

    def closeEvent(self, event):
        if self.job is not None:
            if self.job.cancellation is not None:
                self.close_after_job = True
                self.stop_work()
            else:
                self.activity.appendPlainText("Wait for the current operation to finish before closing.")
            event.ignore()
            return
        if self.server.state() != QProcess.ProcessState.NotRunning:
            self.stop_server()
            if not self.server.waitForFinished(1600):
                self.server.kill()
                if not self.server.waitForFinished(1000):
                    event.ignore()
                    return
        self.preferences.sync()
        super().closeEvent(event)


def run(smoke_test=False):
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Whiteline.Desktop")

    app = QApplication(sys.argv[:1])
    app.setWindowIcon(desktop_icon())
    app.setStyle("Fusion")
    palette = app.palette()
    for role, color in (
        (QPalette.ColorRole.Window, "#141414"),
        (QPalette.ColorRole.WindowText, "#f0f0f0"),
        (QPalette.ColorRole.Base, "#181818"),
        (QPalette.ColorRole.Text, "#f0f0f0"),
        (QPalette.ColorRole.Button, "#272727"),
        (QPalette.ColorRole.ButtonText, "#f0f0f0"),
        (QPalette.ColorRole.Highlight, "#dddddd"),
        (QPalette.ColorRole.HighlightedText, "#141414"),
    ):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    if smoke_test:
        QTimer.singleShot(0, window.close)
    return app.exec()
