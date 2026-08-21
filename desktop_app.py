from __future__ import annotations

import sys
import subprocess
import traceback
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QSettings, QThread, QUrl, Qt, Signal, QObject, QRectF, Slot
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QPainter, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QSoundEffect
except Exception:  # pragma: no cover - optional multimedia backend
    QAudioOutput = None
    QMediaPlayer = None
    QSoundEffect = None
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QDoubleSpinBox,
    QGridLayout,
    QHeaderView,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSplitter,
    QStatusBar,
    QTableView,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from passport_automation.onec_integration import OneCIntegrationConfig, send_onec_exchange_package
from passport_automation.paths import DEFAULT_OUTPUT_DIR_NAME, is_default_output_dir_name
from passport_automation.pipeline import run_pipeline

APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
SOUND_CACHE_DIR = ASSETS_DIR / ".sound_cache"
PNG_LOGO_PATH = APP_DIR / "assets" / "document_ai_logo.png"
SVG_LOGO_PATH = APP_DIR / "assets" / "document_ai_logo.svg"
LOGO_PATH = PNG_LOGO_PATH if PNG_LOGO_PATH.exists() else SVG_LOGO_PATH


def _first_existing_asset(*names: str) -> Path | None:
    for name in names:
        candidate = ASSETS_DIR / name
        if candidate.exists():
            return candidate
    return None


READY_SOUND_PATH = _first_existing_asset("ready.mp3", "Ready.mp3")
BASIC_SOUND_PATH = _first_existing_asset("basic.mp3", "basic_button.mp3", "Basic_button.mp3")
PROCESSING_SOUND_PATH = _first_existing_asset("obrabotka.mp3", "Obrabotka_button.mp3", "processing.mp3")
APP_ICON_PATH = _first_existing_asset("document_ai_icon.png", "document_ai_logo.png")


def default_output_dir(input_dir: Path) -> Path:
    return input_dir / DEFAULT_OUTPUT_DIR_NAME


class PipelineWorker(QObject):
    progress_changed = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        input_dir: Path,
        output_dir: Path,
        render_scale: float,
        skip_regex: str,
        ocr_backend: str = "auto",
    ) -> None:
        super().__init__()
        self.input_dir = input_dir
        self.output_dir = output_dir
        self.render_scale = render_scale
        self.skip_regex = skip_regex
        self.ocr_backend = ocr_backend

    @Slot()
    def run(self) -> None:
        try:
            summary = run_pipeline(
                input_dir=self.input_dir,
                output_dir=self.output_dir,
                render_scale=self.render_scale,
                skip_regex=self.skip_regex,
                ocr_backend=self.ocr_backend,
                progress_callback=self._emit_progress,
            )
            self.finished.emit(summary)
        except Exception:
            self.failed.emit(traceback.format_exc())

    def _emit_progress(self, current: int, total: int, message: str) -> None:
        self.progress_changed.emit(current, total, message)


class OneCTransferWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, output_dir: Path, config: OneCIntegrationConfig) -> None:
        super().__init__()
        self.output_dir = output_dir
        self.config = config

    @Slot()
    def run(self) -> None:
        try:
            result = send_onec_exchange_package(self.output_dir, self.config)
            self.finished.emit(result)
        except Exception:
            self.failed.emit(traceback.format_exc())


class ReportPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, nav_type, is_main_frame):  # type: ignore[override]
        if nav_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            local_path = url.toLocalFile()
            if local_path and not local_path.lower().endswith((".html", ".htm")):
                QDesktopServices.openUrl(url)
                return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)


class CabinetBindingTree(QTreeWidget):
    documents_reassigned = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setColumnCount(2)
        self.setHeaderLabels(["Номер / документ", "Описание"])
        self.setAlternatingRowColors(True)
        self.setRootIsDecorated(True)
        self.setItemsExpandable(True)
        self.setExpandsOnDoubleClick(True)
        self.setIndentation(18)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._dragged_item: QTreeWidgetItem | None = None

    def startDrag(self, supported_actions) -> None:  # type: ignore[override]
        self._dragged_item = self.currentItem()
        super().startDrag(supported_actions)

    def _target_group_item(self, pos) -> QTreeWidgetItem | None:
        target = self.itemAt(pos)
        while target and target.parent() is not None:
            target = target.parent()
        return target

    def dragMoveEvent(self, event) -> None:  # type: ignore[override]
        current = self.currentItem()
        if current is None or current.parent() is None:
            event.ignore()
            return
        target = self._target_group_item(event.position().toPoint())
        if target is None and self.topLevelItemCount() > 0:
            target = self.topLevelItem(0)
        if target is None:
            event.ignore()
            return
        event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # type: ignore[override]
        dragged_item = self._dragged_item or self.currentItem()
        if dragged_item is None or dragged_item.parent() is None:
            event.ignore()
            return

        target_group = self._target_group_item(event.position().toPoint())
        if target_group is None and self.topLevelItemCount() > 0:
            target_group = self.topLevelItem(0)
        if target_group is None:
            event.ignore()
            return

        source_group = dragged_item.parent()
        if source_group is target_group:
            event.acceptProposedAction()
            return

        moved_item = source_group.takeChild(source_group.indexOfChild(dragged_item))
        target_group.addChild(moved_item)
        source_group.setExpanded(True)
        target_group.setExpanded(True)
        self.setCurrentItem(moved_item)
        self.scrollToItem(moved_item)
        self.documents_reassigned.emit()
        self._dragged_item = None
        event.acceptProposedAction()


class PassportAutomationWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = QSettings("DocumentAI", "DocumentExtractor")
        self.current_summary: dict[str, object] | None = None
        self.manual_bindings_path: Path | None = None
        self.documents_csv_path: Path | None = None
        self.cabinets_csv_path: Path | None = None
        self.binding_rows_by_source: dict[str, dict[str, str]] = {}
        self.worker_thread: QThread | None = None
        self.worker: PipelineWorker | None = None
        self.onec_thread: QThread | None = None
        self.onec_worker: OneCTransferWorker | None = None
        self.sound_players: dict[str, object] = {}

        self.setWindowTitle("Document AI • Оцифровка технических документов")
        if APP_ICON_PATH:
            self.setWindowIcon(QIcon(str(APP_ICON_PATH)))
        self.resize(1520, 940)

        self._build_ui()
        self._apply_brand_style()
        self._restore_settings()
        self._setup_audio_feedback()

    def _build_ui(self) -> None:
        self._build_actions()

        central = QWidget()
        central.setObjectName("AppRoot")
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(18, 18, 18, 18)
        root_layout.setSpacing(16)

        root_layout.addWidget(self._build_brand_header())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        root_layout.addWidget(splitter)

        left_panel = QWidget()
        left_panel.setObjectName("LeftPanel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(14)

        title = QLabel("Панель управления OCR-конвейером")
        title.setObjectName("SectionTitle")
        subtitle = QLabel(
            "Выберите папку с PDF-паспортами, запустите обработку и проверьте "
            "результат во встроенном отчёте и выгрузках для 1С."
        )
        subtitle.setObjectName("SectionSubtitle")
        subtitle.setWordWrap(True)
        left_layout.addWidget(title)
        left_layout.addWidget(subtitle)

        settings_group = QGroupBox("Параметры запуска")
        settings_group.setObjectName("CardGroup")
        settings_layout = QVBoxLayout(settings_group)
        settings_layout.setContentsMargins(16, 26, 16, 16)
        settings_layout.setSpacing(12)

        self.input_dir_edit = QLineEdit()
        self.output_dir_edit = QLineEdit()
        self.skip_regex_edit = QLineEdit(r"(Задача\s*1|Разбор|Экранная форма|^refr\.pdf$)")
        self.input_dir_edit.setPlaceholderText("Например: .../examples/generated")
        self.output_dir_edit.setPlaceholderText("Например: .../Результат_оцифровки")
        self.skip_regex_edit.setPlaceholderText("Например: (Задача\\s*1|Разбор|Экранная форма|^refr\\.pdf$)")
        self.render_scale_combo = QComboBox()
        for value in (1.50, 1.75, 2.00, 2.25, 2.50, 2.75, 3.00):
            self.render_scale_combo.addItem(f"{value:.2f}", value)
        self.render_scale_combo.setCurrentIndex(self.render_scale_combo.findData(2.0))

        input_row = self._build_path_row(self.input_dir_edit, self.choose_input_dir)
        output_row = self._build_path_row(self.output_dir_edit, self.choose_output_dir)
        settings_layout.addWidget(
            self._build_field_block(
                "Папка с паспортами",
                "Каталог, где лежат PDF-паспорта оборудования для обработки.",
                input_row,
            )
        )
        settings_layout.addWidget(
            self._build_field_block(
                "Папка результата",
                "Сюда будут сохранены отчёт, CSV/XLSX, штрихкоды и обновлённые PDF.",
                output_row,
            )
        )
        settings_layout.addWidget(
            self._build_field_block(
                "Масштаб рендера PDF",
                "Чем больше значение, тем лучше качество OCR, но обработка идёт чуть дольше.",
                self.render_scale_combo,
            )
        )
        settings_layout.addWidget(
            self._build_field_block(
                "Шаблон пропуска служебных PDF",
                "Регулярное выражение для файлов, которые не нужно обрабатывать как паспорта.",
                self.skip_regex_edit,
            )
        )
        left_layout.addWidget(settings_group)

        onec_group = QGroupBox("Интеграция с 1С")
        onec_group.setObjectName("CardGroup")
        onec_layout = QVBoxLayout(onec_group)
        onec_layout.setContentsMargins(16, 26, 16, 16)
        onec_layout.setSpacing(12)
        onec_hint = QLabel(
            "Для учебной 1С можно оставить логин, пароль и токен пустыми. "
            "Обязателен только HTTP endpoint опубликованного сервиса."
        )
        onec_hint.setWordWrap(True)
        onec_hint.setObjectName("HintText")
        self.onec_endpoint_edit = QLineEdit()
        self.onec_username_edit = QLineEdit()
        self.onec_password_edit = QLineEdit()
        self.onec_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.onec_token_edit = QLineEdit()
        self.onec_token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.onec_endpoint_edit.setPlaceholderText(
            "Например: http://localhost/passportdemo/hs/passport-exchange/upload"
        )
        self.onec_username_edit.setPlaceholderText("Введите логин, если сервис 1С его требует")
        self.onec_password_edit.setPlaceholderText("Введите пароль, если сервис 1С его требует")
        self.onec_token_edit.setPlaceholderText("Или вставьте Bearer-токен, если он используется")
        self.onec_timeout_spin = QDoubleSpinBox()
        self.onec_timeout_spin.setRange(5, 300)
        self.onec_timeout_spin.setDecimals(0)
        self.onec_timeout_spin.setSingleStep(5)
        self.onec_timeout_spin.setValue(30)
        self.onec_timeout_spin.setSuffix(" сек")
        self.onec_send_format_combo = QComboBox()
        self.onec_send_format_combo.addItem("ZIP пакет", "zip")
        self.onec_send_format_combo.addItem("JSON пакет", "json")
        self.onec_verify_ssl_check = QCheckBox("Проверять SSL-сертификат")
        self.onec_verify_ssl_check.setChecked(True)
        self.onec_auto_send_check = QCheckBox("Автоматически отправлять после обработки")
        self.onec_status_label = QLabel("Отправка в 1С ещё не выполнялась")
        self.onec_status_label.setWordWrap(True)
        self.onec_status_label.setObjectName("MutedText")
        onec_layout.addWidget(onec_hint)
        onec_layout.addWidget(
            self._build_field_block(
                "HTTP endpoint 1С",
                "Адрес опубликованного HTTP-сервиса 1С, который принимает пакет обмена.",
                self.onec_endpoint_edit,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Логин",
                "Заполняется только если сервис 1С защищён basic-аутентификацией.",
                self.onec_username_edit,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Пароль",
                "Пароль к логину выше. Для учебной локальной 1С обычно не нужен.",
                self.onec_password_edit,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Bearer токен",
                "Альтернатива логину и паролю, если сервис принимает токен авторизации.",
                self.onec_token_edit,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Таймаут, сек",
                "Сколько секунд ждать ответ 1С перед прерыванием отправки.",
                self.onec_timeout_spin,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Формат обмена",
                "ZIP подходит для боевого обмена, JSON удобнее для учебной 1С и отладки.",
                self.onec_send_format_combo,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Проверка SSL-сертификата",
                "Оставьте включённым для HTTPS-сервисов. Отключайте только для локального тестового сервиса с самоподписанным сертификатом.",
                self.onec_verify_ssl_check,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Автоотправка в 1С",
                "Если включено, пакет обмена уйдёт в 1С сразу после завершения OCR-обработки.",
                self.onec_auto_send_check,
            )
        )
        onec_layout.addWidget(
            self._build_field_block(
                "Статус обмена",
                "Показывает результат последней отправки пакета в 1С.",
                self.onec_status_label,
            )
        )
        left_layout.addWidget(onec_group)

        buttons_group = QGroupBox("Действия")
        buttons_group.setObjectName("CardGroup")
        buttons_layout = QGridLayout(buttons_group)
        self.start_button = QPushButton("Запустить обработку")
        self.start_button.setProperty("variant", "primary")
        self.start_button.clicked.connect(self.start_processing)
        self.open_output_button = QPushButton("Открыть папку результата")
        self.open_output_button.clicked.connect(lambda: self.open_summary_path("output_dir"))
        self.open_report_button = QPushButton("Открыть HTML-отчёт")
        self.open_report_button.clicked.connect(lambda: self.open_summary_path("report_html"))
        self.open_csv_button = QPushButton("Открыть CSV для 1С")
        self.open_csv_button.clicked.connect(lambda: self.open_summary_path("documents_for_1c_csv"))
        self.open_xlsx_button = QPushButton("Открыть Excel")
        self.open_xlsx_button.clicked.connect(lambda: self.open_summary_path("documents_xlsx"))
        self.open_stamped_button = QPushButton("Открыть PDF со штрихкодами")
        self.open_stamped_button.clicked.connect(lambda: self.open_summary_path("stamped_pdfs_dir"))
        self.open_journal_button = QPushButton("Открыть журнал ключей")
        self.open_journal_button.clicked.connect(lambda: self.open_summary_path("digital_key_journal_csv"))
        self.open_cabinets_button = QPushButton("Открыть CSV шкафов")
        self.open_cabinets_button.clicked.connect(lambda: self.open_summary_path("cabinets_csv"))
        self.open_bindings_button = QPushButton("Открыть карточки привязки")
        self.open_bindings_button.clicked.connect(lambda: self.open_summary_path("manual_bindings_html"))
        self.open_onec_package_button = QPushButton("Открыть пакет 1С")
        self.open_onec_package_button.clicked.connect(lambda: self.open_summary_path("onec_exchange_zip"))
        self.open_onec_exchange_log_button = QPushButton("Открыть журнал обмена 1С")
        self.open_onec_exchange_log_button.clicked.connect(lambda: self.open_summary_path("onec_exchange_log"))
        self.send_to_onec_button = QPushButton("Отправить в 1С")
        self.send_to_onec_button.setProperty("variant", "primary")
        self.send_to_onec_button.clicked.connect(self.send_to_onec)

        buttons_layout.addWidget(self.start_button, 0, 0, 1, 2)
        buttons_layout.addWidget(self.open_output_button, 1, 0)
        buttons_layout.addWidget(self.open_report_button, 1, 1)
        buttons_layout.addWidget(self.open_csv_button, 2, 0)
        buttons_layout.addWidget(self.open_xlsx_button, 2, 1)
        buttons_layout.addWidget(self.open_stamped_button, 3, 0)
        buttons_layout.addWidget(self.open_journal_button, 3, 1)
        buttons_layout.addWidget(self.open_cabinets_button, 4, 0)
        buttons_layout.addWidget(self.open_bindings_button, 4, 1)
        buttons_layout.addWidget(self.open_onec_package_button, 5, 0)
        buttons_layout.addWidget(self.open_onec_exchange_log_button, 5, 1)
        buttons_layout.addWidget(self.send_to_onec_button, 6, 0, 1, 2)
        left_layout.addWidget(buttons_group)

        summary_group = QGroupBox("Статус")
        summary_group.setObjectName("CardGroup")
        summary_layout = QVBoxLayout(summary_group)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_label = QLabel("Ожидание запуска")
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("StatusText")
        self.summary_label = QLabel("Документы не обработаны")
        self.summary_label.setWordWrap(True)
        self.summary_label.setObjectName("SummaryText")
        summary_layout.addWidget(self.progress_bar)
        summary_layout.addWidget(self.status_label)
        summary_layout.addWidget(self.summary_label)
        left_layout.addWidget(summary_group)

        log_group = QGroupBox("Журнал")
        log_group.setObjectName("CardGroup")
        log_layout = QVBoxLayout(log_group)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        log_layout.addWidget(self.log_box)
        left_layout.addWidget(log_group, stretch=1)

        left_layout.addStretch(1)

        left_panel.setMinimumWidth(470)

        left_scroll = QScrollArea()
        left_scroll.setObjectName("LeftPanelScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(470)
        left_scroll.setMaximumWidth(560)
        left_scroll.setWidget(left_panel)

        right_panel = QWidget()
        right_panel.setObjectName("RightPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("MainTabs")
        self.tabs.setDocumentMode(False)
        self.report_view = QWebEngineView()
        self.report_view.setPage(ReportPage(self.report_view))
        self.report_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
        self.report_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False
        )
        self.report_view.setHtml(
            "<html><body style='font-family:Arial,sans-serif;padding:36px;background:#f4f9ff;color:#163b66;'>"
            "<div style='max-width:760px;margin:0 auto;background:white;border:1px solid #d9e8f8;"
            "border-radius:24px;padding:28px 32px;box-shadow:0 16px 32px rgba(14,90,156,.08);'>"
            "<div style='font-size:12px;font-weight:700;letter-spacing:.18em;color:#0b79cd;'>"
            "DOCUMENT AI · ДЕМО</div>"
            "<h2 style='margin:10px 0 12px 0;font-size:28px;'>Отчёт появится здесь после обработки</h2>"
            "<p style='font-size:15px;line-height:1.6;color:#496683;'>"
            "После запуска OCR-конвейера HTML-отчёт откроется прямо в этой вкладке. "
            "Здесь же будут доступны карточки шкафов, штрихкоды, OCR-текст и выгрузка для 1С."
            "</p></div></body></html>"
        )
        self.tabs.addTab(self.report_view, "Отчёт")

        one_c_tab = QWidget()
        one_c_layout = QVBoxLayout(one_c_tab)
        one_c_hint = QLabel(
            "Здесь отображается табличная выгрузка для дальнейшей загрузки в 1С "
            "из файла documents_for_1c.csv."
        )
        one_c_hint.setWordWrap(True)
        one_c_hint.setObjectName("HintText")
        self.one_c_table = QTableView()
        self.one_c_table.setAlternatingRowColors(True)
        self.one_c_table.setSortingEnabled(True)
        self.one_c_table.verticalHeader().hide()
        self.one_c_table.setCornerButtonEnabled(False)
        self.one_c_table.horizontalHeader().setStretchLastSection(True)
        one_c_layout.addWidget(one_c_hint)
        one_c_layout.addWidget(self.one_c_table)
        self.tabs.addTab(one_c_tab, "Выгрузка 1С")

        cabinet_tab = QWidget()
        cabinet_layout = QVBoxLayout(cabinet_tab)
        cabinet_hint = QLabel(
            "Здесь отображается сводная таблица шкафов и связанных с ними паспортов."
        )
        cabinet_hint.setWordWrap(True)
        cabinet_hint.setObjectName("HintText")
        self.cabinet_table = QTableView()
        self.cabinet_table.setAlternatingRowColors(True)
        self.cabinet_table.setSortingEnabled(True)
        self.cabinet_table.verticalHeader().hide()
        self.cabinet_table.setCornerButtonEnabled(False)
        self.cabinet_table.horizontalHeader().setStretchLastSection(True)
        cabinet_layout.addWidget(cabinet_hint)
        cabinet_layout.addWidget(self.cabinet_table)
        self.tabs.addTab(cabinet_tab, "Шкафы")

        bindings_tab = QWidget()
        bindings_layout = QVBoxLayout(bindings_tab)
        bindings_hint = QLabel(
            "Здесь можно вручную объединить одиночные паспорта в шкаф или комплект, "
            "если система не нашла явный признак в документах."
        )
        bindings_hint.setWordWrap(True)
        bindings_hint.setObjectName("HintText")
        bindings_actions = QWidget()
        bindings_actions_layout = QGridLayout(bindings_actions)
        bindings_actions_layout.setContentsMargins(0, 0, 0, 0)
        bindings_actions_layout.setHorizontalSpacing(10)
        bindings_actions_layout.setVerticalSpacing(10)
        self.create_cabinet_button = QPushButton("Создать шкаф")
        self.create_cabinet_button.clicked.connect(self.create_manual_cabinet)
        self.move_to_selected_cabinet_button = QPushButton("Перенести выбранный документ в выбранный шкаф")
        self.move_to_selected_cabinet_button.clicked.connect(self.move_selected_table_document_to_selected_group)
        self.move_to_unassigned_button = QPushButton("Оставить выбранный документ отдельно")
        self.move_to_unassigned_button.clicked.connect(self.move_selected_table_document_to_unassigned)
        self.save_bindings_button = QPushButton("Сохранить привязки")
        self.save_bindings_button.clicked.connect(self.save_manual_bindings)
        self.apply_bindings_button = QPushButton("Применить привязки и обновить")
        self.apply_bindings_button.clicked.connect(self.apply_manual_bindings_and_refresh)
        bindings_actions_layout.addWidget(self.create_cabinet_button, 0, 0)
        bindings_actions_layout.addWidget(self.move_to_selected_cabinet_button, 0, 1)
        bindings_actions_layout.addWidget(self.move_to_unassigned_button, 0, 2)
        bindings_actions_layout.addWidget(self.save_bindings_button, 1, 0)
        bindings_actions_layout.addWidget(self.apply_bindings_button, 1, 1, 1, 2)
        bindings_splitter = QSplitter(Qt.Orientation.Vertical)
        bindings_splitter.setChildrenCollapsible(False)
        bindings_splitter.setHandleWidth(8)
        self.binding_tree = CabinetBindingTree()
        self.binding_tree.setMinimumHeight(250)
        self.binding_tree.documents_reassigned.connect(self.on_binding_tree_changed)
        self.binding_tree.itemSelectionChanged.connect(self.sync_binding_tree_selection_to_table)
        self.bindings_table = QTableView()
        self.bindings_table.setAlternatingRowColors(True)
        self.bindings_table.setSortingEnabled(False)
        self.bindings_table.setMinimumHeight(180)
        self.bindings_table.verticalHeader().hide()
        self.bindings_table.setCornerButtonEnabled(False)
        self.bindings_table.horizontalHeader().setStretchLastSection(True)
        bindings_splitter.addWidget(self.binding_tree)
        bindings_splitter.addWidget(self.bindings_table)
        bindings_splitter.setStretchFactor(0, 3)
        bindings_splitter.setStretchFactor(1, 2)
        bindings_splitter.setSizes([360, 220])
        bindings_layout.addWidget(bindings_hint)
        bindings_layout.addWidget(bindings_actions)
        bindings_layout.addWidget(bindings_splitter)
        self.tabs.addTab(bindings_tab, "Ручная привязка")

        right_layout.addWidget(self.tabs)

        splitter.addWidget(left_scroll)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([460, 1060])

        self._set_actions_enabled(False)
        self.setCentralWidget(central)
        self.setStatusBar(QStatusBar())

        self.input_dir_edit.textChanged.connect(self._sync_default_output_dir)

    def _build_brand_header(self) -> QWidget:
        hero = QWidget()
        hero.setObjectName("BrandHero")
        layout = QHBoxLayout(hero)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(26)

        logo_label = QLabel()
        logo_label.setObjectName("BrandLogo")
        logo_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        logo_label.setFixedSize(560, 190)
        logo_label.setScaledContents(False)
        logo_pixmap = self._load_brand_pixmap(LOGO_PATH, 520, 180)
        if not logo_pixmap.isNull():
            logo_label.setPixmap(logo_pixmap)
        else:
            logo_label.setText("DOCUMENT AI\nLOCAL PIPELINE")
        layout.addWidget(logo_label, 0, Qt.AlignmentFlag.AlignVCenter)

        text_column = QVBoxLayout()
        text_column.setSpacing(8)

        eyebrow = QLabel("DOCUMENT AI · ЛОКАЛЬНАЯ ОБРАБОТКА")
        eyebrow.setObjectName("BrandEyebrow")
        headline = QLabel("Цифровая обработка паспортов оборудования")
        headline.setObjectName("BrandTitle")
        headline.setWordWrap(True)
        description = QLabel(
            "Промышленное рабочее окно для OCR, нанесения штрихкодов, проверки качества "
            "и подготовки данных для 1С."
        )
        description.setObjectName("BrandDescription")
        description.setWordWrap(True)

        chips_layout = QHBoxLayout()
        chips_layout.setContentsMargins(0, 8, 0, 0)
        chips_layout.setSpacing(10)
        for chip_text in ["OCR", "PDF", "Excel", "VLM + LLM · ДЕМО"]:
            chip = QLabel(chip_text)
            chip.setObjectName("BrandChip")
            chips_layout.addWidget(chip)
        chips_layout.addStretch(1)

        text_column.addWidget(eyebrow)
        text_column.addWidget(headline)
        text_column.addWidget(description)
        text_column.addLayout(chips_layout)
        text_column.addStretch(1)

        layout.addLayout(text_column, 1)
        return hero

    @staticmethod
    def _load_brand_pixmap(path: Path, width: int, height: int) -> QPixmap:
        if not path.exists():
            return QPixmap()
        if path.suffix.lower() != ".svg":
            pixmap = QPixmap(str(path))
            if pixmap.isNull():
                return QPixmap()
            return pixmap.scaled(
                width,
                height,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        try:
            from PySide6.QtSvg import QSvgRenderer
        except Exception:
            return QPixmap()

        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            return QPixmap()

        device_ratio = 2.0
        pixmap = QPixmap(int(width * device_ratio), int(height * device_ratio))
        pixmap.fill(Qt.GlobalColor.transparent)
        pixmap.setDevicePixelRatio(device_ratio)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, width, height))
        painter.end()
        return pixmap

    def _apply_brand_style(self) -> None:
        self.setStyleSheet(
            """
            QWidget#AppRoot {
                background: #f3f8ff;
                color: #173b62;
            }
            QWidget#LeftPanel, QWidget#RightPanel, QScrollArea#LeftPanelScroll {
                background: transparent;
            }
            QScrollArea#LeftPanelScroll {
                border: none;
            }
            QWidget#BrandHero {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #ffffff, stop:0.55 #f5fbff, stop:1 #dfeefe);
                border: 1px solid #c9def4;
                border-radius: 28px;
            }
            QLabel#BrandEyebrow {
                color: #0b79cd;
                font-size: 12px;
                font-weight: 700;
                letter-spacing: 0.22em;
            }
            QLabel#BrandTitle {
                color: #0f4f82;
                font-size: 30px;
                font-weight: 800;
            }
            QLabel#BrandDescription {
                color: #4f6f90;
                font-size: 15px;
                line-height: 1.45em;
            }
            QLabel#BrandChip {
                background: #ffffff;
                color: #0a67b0;
                border: 1px solid #b7d5f5;
                border-radius: 16px;
                padding: 6px 12px;
                font-size: 12px;
                font-weight: 700;
            }
            QLabel#SectionTitle {
                color: #0f4f82;
                font-size: 23px;
                font-weight: 800;
                margin-top: 6px;
            }
            QLabel#FieldLabel {
                color: #0f4f82;
                font-size: 13px;
                font-weight: 800;
                margin-top: 2px;
            }
            QLabel#FieldHint {
                color: #6f89a3;
                font-size: 12px;
                line-height: 1.35em;
            }
            QLabel#SectionSubtitle, QLabel#HintText, QLabel#MutedText {
                color: #5a748f;
                font-size: 13px;
            }
            QLabel#StatusText {
                color: #27537e;
                font-size: 14px;
                font-weight: 700;
            }
            QLabel#SummaryText {
                color: #4f6f90;
                font-size: 13px;
            }
            QGroupBox {
                background: #ffffff;
                border: 1px solid #d4e4f5;
                border-radius: 20px;
                margin-top: 10px;
                padding: 34px 14px 16px 14px;
                font-weight: 700;
                color: #0f4f82;
            }
            QGroupBox::title {
                subcontrol-origin: padding;
                subcontrol-position: top left;
                left: 18px;
                top: 8px;
                padding: 0;
                background: transparent;
                color: #0f5f9d;
            }
            QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox,
            QTableView, QTreeWidget {
                background: #ffffff;
                border: 1px solid #cfe0f2;
                border-radius: 12px;
                padding: 8px 10px;
                color: #173b62;
                alternate-background-color: #f5faff;
                gridline-color: #d9e7f5;
                selection-background-color: #d8ebff;
                selection-color: #173b62;
            }
            QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
            QDoubleSpinBox:focus, QTableView:focus, QTreeWidget:focus {
                border: 1px solid #0b79cd;
            }
            QHeaderView::section {
                background: #edf5ff;
                color: #1e4d7b;
                border: 1px solid #d3e2f2;
                border-left: none;
                border-top: none;
                padding: 8px 10px;
                font-weight: 700;
            }
            QHeaderView::section:vertical,
            QTableCornerButton::section {
                background: #edf5ff;
                color: #1e4d7b;
                border: 1px solid #d3e2f2;
            }
            QHeaderView {
                background: #edf5ff;
            }
            QTableView::item {
                padding: 6px 8px;
            }
            QPushButton {
                background: #ffffff;
                color: #0f5f9d;
                border: 1px solid #abd0f3;
                border-radius: 12px;
                padding: 10px 14px;
                font-weight: 700;
            }
            QPushButton:hover {
                background: #ebf5ff;
                border-color: #0b79cd;
            }
            QPushButton:pressed {
                background: #d8ebff;
            }
            QPushButton[variant="primary"] {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #1186d8, stop:1 #0f5f9d);
                color: #ffffff;
                border: 1px solid #0d5f9c;
            }
            QPushButton[variant="primary"]:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #2494e2, stop:1 #136bac);
            }
            QPushButton[variant="primary"]:pressed {
                background: #0c5d99;
            }
            QCheckBox {
                color: #1e4d7b;
                font-size: 13px;
                font-weight: 700;
                spacing: 10px;
                padding: 2px 0 2px 0;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
            }
            QTabWidget::pane {
                border: 1px solid #d4e4f5;
                border-radius: 20px;
                background: #ffffff;
                margin-top: 8px;
            }
            QTabWidget::tab-bar {
                alignment: left;
            }
            QTabBar {
                background: transparent;
            }
            QTabBar::tab {
                background: #e8f3ff;
                color: #3c6387;
                padding: 11px 18px;
                border-top-left-radius: 14px;
                border-top-right-radius: 14px;
                margin-right: 6px;
                font-weight: 700;
                border: 1px solid #d4e4f5;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #0b79cd;
                border-color: #d4e4f5;
                margin-bottom: -1px;
            }
            QProgressBar {
                min-height: 16px;
                background: #e9f2fb;
                border: 1px solid #d0e1f3;
                border-radius: 9px;
                text-align: center;
                color: #0f4f82;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #1090df, stop:1 #0d61a0);
                border-radius: 8px;
            }
            QStatusBar {
                background: #0f5f9d;
                color: #ffffff;
            }
            QMenuBar {
                background: #ffffff;
                color: #173b62;
                border-bottom: 1px solid #d9e8f8;
            }
            QMenuBar::item {
                padding: 8px 12px;
                border-radius: 8px;
            }
            QMenuBar::item:selected {
                background: #ebf5ff;
            }
            QSplitter::handle {
                background: transparent;
            }
            QScrollBar:vertical {
                background: transparent;
                width: 12px;
                margin: 8px 0;
            }
            QScrollBar::handle:vertical {
                background: #b6d4f2;
                min-height: 30px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical:hover {
                background: #8ebae7;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
                background: none;
                border: none;
            }
            """
        )

    def _build_actions(self) -> None:
        exit_action = QAction("Выход", self)
        exit_action.triggered.connect(self.close)
        self.menuBar().addAction(exit_action)

    def _build_path_row(self, line_edit: QLineEdit, browse_slot) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(line_edit)
        button = QPushButton("Обзор…")
        button.clicked.connect(browse_slot)
        layout.addWidget(button)
        return container

    def _build_field_block(self, title: str, hint: str, widget: QWidget) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        title_label = QLabel(title)
        title_label.setObjectName("FieldLabel")
        hint_label = QLabel(hint)
        hint_label.setObjectName("FieldHint")
        hint_label.setWordWrap(True)
        layout.addWidget(title_label)
        layout.addWidget(hint_label)
        layout.addWidget(widget)
        return container

    def _setup_audio_feedback(self) -> None:
        if QSoundEffect is None and QMediaPlayer is None:
            self._append_log("Аудио-подсказки отключены: модуль PySide6.QtMultimedia недоступен.")
            return

        self._register_sound("ready", READY_SOUND_PATH, volume=0.85)
        self._register_sound("basic", BASIC_SOUND_PATH, volume=0.45)
        self._register_sound("processing", PROCESSING_SOUND_PATH, volume=0.65)
        self._install_ui_sound_hooks()

    def _register_sound(self, name: str, path: Path | None, volume: float) -> None:
        if path is None:
            self._append_log(f"Аудиофайл для сигнала '{name}' не найден в assets.")
            return

        prepared_path = self._prepare_sound_path(path)
        if prepared_path is None:
            self._append_log(f"Не удалось подготовить аудиофайл для сигнала '{name}': {path.name}")
            return

        if prepared_path.suffix.lower() == ".wav" and QSoundEffect is not None:
            effect = QSoundEffect(self)
            effect.setLoopCount(1)
            effect.setVolume(volume)
            effect.setSource(QUrl.fromLocalFile(str(prepared_path)))
            self.sound_players[name] = effect
            return

        if QMediaPlayer is None or QAudioOutput is None:
            self._append_log(f"MP3-воспроизведение для сигнала '{name}' недоступно в этой сборке.")
            return

        audio_output = QAudioOutput(self)
        audio_output.setVolume(volume)
        player = QMediaPlayer(self)
        player.setAudioOutput(audio_output)
        player.setSource(QUrl.fromLocalFile(str(prepared_path)))
        self.sound_players[name] = (player, audio_output)

    def _prepare_sound_path(self, path: Path) -> Path | None:
        if not path.exists():
            return None
        if path.suffix.lower() == ".wav":
            return path

        if path.suffix.lower() != ".mp3":
            return path

        if sys.platform != "darwin":
            return path

        SOUND_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        wav_path = SOUND_CACHE_DIR / f"{path.stem}.wav"
        if wav_path.exists() and wav_path.stat().st_mtime >= path.stat().st_mtime:
            return wav_path

        try:
            subprocess.run(
                [
                    "/usr/bin/afconvert",
                    "-f",
                    "WAVE",
                    "-d",
                    "LEI16@44100",
                    str(path),
                    str(wav_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            self._append_log(f"Не удалось конвертировать {path.name} в wav: {exc}")
            return None

        return wav_path if wav_path.exists() else None

    def _install_ui_sound_hooks(self) -> None:
        for button in self.findChildren(QPushButton):
            if button is not self.start_button:
                button.clicked.connect(self._play_basic_sound)

        for checkbox in self.findChildren(QCheckBox):
            checkbox.clicked.connect(self._play_basic_sound)

        self.tabs.tabBarClicked.connect(lambda _index: self._play_basic_sound())

    def _play_sound(self, name: str) -> None:
        sound_object = self.sound_players.get(name)
        if sound_object is None:
            return

        try:
            if isinstance(sound_object, tuple):
                player = sound_object[0]
                if hasattr(player, "stop"):
                    player.stop()
                if hasattr(player, "setPosition"):
                    player.setPosition(0)
                if hasattr(player, "play"):
                    player.play()
                return

            if hasattr(sound_object, "isPlaying") and sound_object.isPlaying():
                sound_object.stop()
            if hasattr(sound_object, "play"):
                sound_object.play()
        except Exception:
            # Звук не должен ломать работу основного GUI.
            pass

    @Slot()
    def _play_basic_sound(self) -> None:
        self._play_sound("basic")

    @Slot()
    def _play_processing_sound(self) -> None:
        self._play_sound("processing")

    def _current_render_scale(self) -> float:
        return float(self.render_scale_combo.currentData() or 2.0)

    def _set_render_scale(self, value: float) -> None:
        index = self.render_scale_combo.findData(round(float(value), 2))
        if index < 0:
            index = self.render_scale_combo.findData(2.0)
        if index >= 0:
            self.render_scale_combo.setCurrentIndex(index)

    def _sync_default_output_dir(self, input_text: str) -> None:
        if not input_text.strip():
            return
        current_output = self.output_dir_edit.text().strip()
        if not current_output or is_default_output_dir_name(current_output):
            self.output_dir_edit.setText(str(default_output_dir(Path(input_text).expanduser())))

    def _append_log(self, message: str) -> None:
        self.log_box.appendPlainText(message)

    @staticmethod
    def _summary_value(summary: dict[str, object], *keys: str, default: object = "") -> object:
        for key in keys:
            value = summary.get(key)
            if value not in (None, ""):
                return value
        return default

    def _set_actions_enabled(self, enabled: bool) -> None:
        self.open_output_button.setEnabled(enabled)
        self.open_report_button.setEnabled(enabled)
        self.open_csv_button.setEnabled(enabled)
        self.open_xlsx_button.setEnabled(enabled)
        self.open_stamped_button.setEnabled(enabled)
        self.open_journal_button.setEnabled(enabled)
        self.open_cabinets_button.setEnabled(enabled)
        self.open_bindings_button.setEnabled(enabled)
        self.open_onec_package_button.setEnabled(enabled)
        self.open_onec_exchange_log_button.setEnabled(enabled)
        self.send_to_onec_button.setEnabled(enabled and self.onec_thread is None)
        self.create_cabinet_button.setEnabled(enabled)
        self.move_to_selected_cabinet_button.setEnabled(enabled)
        self.move_to_unassigned_button.setEnabled(enabled)
        self.save_bindings_button.setEnabled(enabled)
        self.apply_bindings_button.setEnabled(enabled)

    def _restore_settings(self) -> None:
        last_input = self.settings.value("input_dir", "", str)
        last_output = self.settings.value("output_dir", "", str)
        last_regex = self.settings.value("skip_regex", r"(Задача\s*1|Разбор|Экранная форма|^refr\.pdf$)", str)
        last_scale = float(self.settings.value("render_scale", 2.0))
        last_onec_endpoint = self.settings.value("onec_endpoint", "", str)
        last_onec_username = self.settings.value("onec_username", "", str)
        last_onec_timeout = float(self.settings.value("onec_timeout", 30))
        last_onec_send_format = self.settings.value("onec_send_format", "zip", str)
        last_onec_verify_ssl = self.settings.value("onec_verify_ssl", True, bool)
        last_onec_auto_send = self.settings.value("onec_auto_send", False, bool)

        if last_input:
            self.input_dir_edit.setText(last_input)
        if last_output:
            self.output_dir_edit.setText(last_output)
        self.skip_regex_edit.setText(last_regex)
        self._set_render_scale(last_scale)
        self.onec_endpoint_edit.setText(last_onec_endpoint)
        self.onec_username_edit.setText(last_onec_username)
        self.onec_timeout_spin.setValue(last_onec_timeout)
        send_format_index = self.onec_send_format_combo.findData(last_onec_send_format)
        if send_format_index >= 0:
            self.onec_send_format_combo.setCurrentIndex(send_format_index)
        self.onec_verify_ssl_check.setChecked(bool(last_onec_verify_ssl))
        self.onec_auto_send_check.setChecked(bool(last_onec_auto_send))

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.settings.setValue("input_dir", self.input_dir_edit.text().strip())
        self.settings.setValue("output_dir", self.output_dir_edit.text().strip())
        self.settings.setValue("skip_regex", self.skip_regex_edit.text().strip())
        self.settings.setValue("render_scale", self._current_render_scale())
        self.settings.setValue("onec_endpoint", self.onec_endpoint_edit.text().strip())
        self.settings.setValue("onec_username", self.onec_username_edit.text().strip())
        self.settings.remove("onec_password")
        self.settings.remove("onec_token")
        self.settings.setValue("onec_timeout", int(self.onec_timeout_spin.value()))
        self.settings.setValue("onec_send_format", self.onec_send_format_combo.currentData())
        self.settings.setValue("onec_verify_ssl", self.onec_verify_ssl_check.isChecked())
        self.settings.setValue("onec_auto_send", self.onec_auto_send_check.isChecked())
        super().closeEvent(event)

    def choose_input_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Выберите папку с PDF-паспортами",
            self.input_dir_edit.text().strip() or str(Path.cwd()),
        )
        if chosen:
            self.input_dir_edit.setText(chosen)

    def choose_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Выберите папку для результата",
            self.output_dir_edit.text().strip() or self.input_dir_edit.text().strip() or str(Path.cwd()),
        )
        if chosen:
            self.output_dir_edit.setText(chosen)

    def start_processing(self) -> None:
        input_text = self.input_dir_edit.text().strip()
        if not input_text:
            QMessageBox.warning(self, "Нет входной папки", "Укажите папку с PDF-паспортами.")
            return

        input_dir = Path(input_text).expanduser()
        if not input_dir.exists():
            QMessageBox.warning(self, "Папка не найдена", f"Не удалось найти папку:\n{input_dir}")
            return

        output_text = self.output_dir_edit.text().strip()
        output_dir = Path(output_text).expanduser() if output_text else default_output_dir(input_dir)
        self.output_dir_edit.setText(str(output_dir))

        self.start_button.setEnabled(False)
        self._set_actions_enabled(False)
        self.progress_bar.setRange(0, 0)
        self.status_label.setText("Подготовка к обработке…")
        self.summary_label.setText("Выполняется OCR и генерация выгрузок")
        self.log_box.clear()
        self.tabs.setCurrentIndex(0)
        self._append_log(f"Входная папка: {input_dir}")
        self._append_log(f"Папка результата: {output_dir}")
        self._play_processing_sound()

        self.worker_thread = QThread(self)
        self.worker = PipelineWorker(
            input_dir=input_dir.resolve(),
            output_dir=output_dir.resolve(),
            render_scale=self._current_render_scale(),
            skip_regex=self.skip_regex_edit.text().strip(),
            ocr_backend="auto",
        )
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.run)
        self.worker.progress_changed.connect(self.on_progress_changed)
        self.worker.finished.connect(self.on_processing_finished)
        self.worker.failed.connect(self.on_processing_failed)
        self.worker.finished.connect(self.worker_thread.quit)
        self.worker.failed.connect(self.worker_thread.quit)
        self.worker_thread.finished.connect(self.worker_thread.deleteLater)
        self.worker_thread.start()

    @Slot(int, int, str)
    def on_progress_changed(self, current: int, total: int, message: str) -> None:
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(current)
        else:
            self.progress_bar.setRange(0, 0)

        self.status_label.setText(message)
        self.statusBar().showMessage(message)
        self._append_log(message)

    @Slot(object)
    def on_processing_finished(self, summary: dict[str, object]) -> None:
        self.current_summary = summary
        self.start_button.setEnabled(True)
        self._set_actions_enabled(True)
        total = int(summary.get("pdf_count", 0))
        documents_processed = int(self._summary_value(summary, "documents_processed", "processed_documents", default=0))
        documents_flagged = int(self._summary_value(summary, "documents_flagged", "flagged_documents", default=0))
        report_html = Path(str(self._summary_value(summary, "report_html", "report_path")))
        documents_for_1c_csv = Path(str(self._summary_value(summary, "documents_for_1c_csv", "documents_1c_csv")))
        documents_csv = Path(str(self._summary_value(summary, "documents_csv")))
        cabinets_csv = Path(str(self._summary_value(summary, "cabinets_csv")))
        manual_bindings_csv = Path(str(self._summary_value(summary, "manual_bindings_csv")))
        parts_registry_csv = self._summary_value(summary, "parts_registry_csv", default="")
        parts_registry_xlsx = self._summary_value(summary, "parts_registry_xlsx", default="")
        digital_key_journal_csv = self._summary_value(summary, "digital_key_journal_csv", default="")
        documents_xlsx = self._summary_value(summary, "documents_xlsx", default="")
        stamped_pdfs_dir = self._summary_value(summary, "stamped_pdfs_dir", default="")
        manual_bindings_html = self._summary_value(summary, "manual_bindings_html", default="")
        onec_exchange_json = self._summary_value(summary, "onec_exchange_json", default="")
        onec_exchange_zip = self._summary_value(summary, "onec_exchange_zip", default="")
        onec_exchange_log = self._summary_value(summary, "onec_exchange_log", default="")
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(max(total, 1))
        self.summary_label.setText(
            f"Обработано документов: {documents_processed}. "
            f"На ручную проверку помечено: {documents_flagged}."
        )
        self.status_label.setText("Готово")
        self.statusBar().showMessage("Обработка завершена")
        self._play_sound("ready")

        self.report_view.load(QUrl.fromLocalFile(str(report_html)))
        self._load_csv_into_table(documents_for_1c_csv, self.one_c_table)
        self._load_csv_into_table(cabinets_csv, self.cabinet_table)
        self.documents_csv_path = documents_csv
        self.cabinets_csv_path = cabinets_csv
        self.manual_bindings_path = manual_bindings_csv
        self._load_manual_binding_workspace(documents_csv, cabinets_csv, manual_bindings_csv)
        self.tabs.setCurrentIndex(0)

        self._append_log(f"HTML-отчёт: {report_html}")
        self._append_log(f"CSV для 1С: {documents_for_1c_csv}")
        self._append_log(f"Реестр деталей CSV: {parts_registry_csv}")
        self._append_log(f"Реестр деталей Excel: {parts_registry_xlsx}")
        self._append_log(f"Журнал цифрового ключа: {digital_key_journal_csv}")
        self._append_log(f"CSV шкафов: {cabinets_csv}")
        self._append_log(f"Карточки привязки: {manual_bindings_html}")
        self._append_log(f"PDF со штрихкодами: {stamped_pdfs_dir}")
        self._append_log(f"Excel: {documents_xlsx}")
        self._append_log(f"Пакет 1С JSON: {onec_exchange_json}")
        self._append_log(f"Пакет 1С ZIP: {onec_exchange_zip}")
        self._append_log(f"Журнал обмена 1С: {onec_exchange_log}")
        self._append_log(f"OCR backend: {self._summary_value(summary, 'ocr_backend', default='auto')}")
        self.onec_status_label.setText("Пакет обмена 1С собран и готов к отправке")

        self.worker = None
        self.worker_thread = None

        if self.onec_auto_send_check.isChecked():
            if self.onec_endpoint_edit.text().strip():
                self.send_to_onec()
            else:
                self._append_log("Автоотправка в 1С включена, но endpoint не указан.")
                self.onec_status_label.setText("Автоотправка пропущена: не указан HTTP endpoint 1С")

    @Slot(str)
    def on_processing_failed(self, traceback_text: str) -> None:
        self.start_button.setEnabled(True)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.status_label.setText("Ошибка обработки")
        self.summary_label.setText("Не удалось завершить обработку")
        self.statusBar().showMessage("Ошибка обработки")
        self._append_log(traceback_text)
        QMessageBox.critical(
            self,
            "Ошибка обработки",
            "Во время обработки произошла ошибка.\n\nПодробности сохранены в журнале.",
        )
        self.worker = None
        self.worker_thread = None

    def _build_onec_config(self) -> OneCIntegrationConfig:
        return OneCIntegrationConfig(
            endpoint=self.onec_endpoint_edit.text().strip(),
            username=self.onec_username_edit.text().strip(),
            password=self.onec_password_edit.text(),
            token=self.onec_token_edit.text().strip(),
            timeout_seconds=int(self.onec_timeout_spin.value()),
            verify_ssl=self.onec_verify_ssl_check.isChecked(),
            send_format=str(self.onec_send_format_combo.currentData()),
        )

    def send_to_onec(self) -> None:
        if self.onec_thread is not None:
            QMessageBox.information(self, "Отправка уже выполняется", "Дождитесь завершения текущего обмена с 1С.")
            return
        if not self.current_summary:
            QMessageBox.information(self, "Нет результата", "Сначала выполните обработку документов.")
            return

        config = self._build_onec_config()
        if not config.endpoint:
            QMessageBox.warning(self, "Нет endpoint", "Укажите HTTP endpoint опубликованного сервиса 1С.")
            return

        output_dir = Path(str(self._summary_value(self.current_summary, "output_dir")))
        self.send_to_onec_button.setEnabled(False)
        self.onec_status_label.setText("Идёт отправка пакета в 1С…")
        self.statusBar().showMessage("Идёт отправка пакета в 1С…")
        self._append_log(
            f"Запускается отправка в 1С: endpoint={config.endpoint}, формат={config.send_format}, "
            f"SSL={'on' if config.verify_ssl else 'off'}"
        )

        self.onec_thread = QThread(self)
        self.onec_worker = OneCTransferWorker(output_dir=output_dir, config=config)
        self.onec_worker.moveToThread(self.onec_thread)
        self.onec_thread.started.connect(self.onec_worker.run)
        self.onec_worker.finished.connect(self.on_onec_transfer_finished)
        self.onec_worker.failed.connect(self.on_onec_transfer_failed)
        self.onec_worker.finished.connect(self.onec_thread.quit)
        self.onec_worker.failed.connect(self.onec_thread.quit)
        self.onec_thread.finished.connect(self.onec_thread.deleteLater)
        self.onec_thread.start()

    @Slot(object)
    def on_onec_transfer_finished(self, result) -> None:
        success_text = "успешно" if result.success else "с ошибкой"
        self.send_to_onec_button.setEnabled(True)
        self.onec_status_label.setText(
            f"Отправка в 1С завершена {success_text}. HTTP {result.status_code}. Пакет: {Path(result.package_path).name}"
        )
        self.statusBar().showMessage("Обмен с 1С завершён")
        self._append_log(
            f"Отправка в 1С завершена: success={result.success}, status={result.status_code}, "
            f"endpoint={result.endpoint}"
        )
        if result.response_text:
            self._append_log(f"Ответ 1С: {result.response_text}")

        if not result.success:
            QMessageBox.warning(
                self,
                "Ошибка обмена с 1С",
                f"Пакет был отправлен, но сервис вернул ошибку.\n\nHTTP статус: {result.status_code}",
            )

        self.onec_worker = None
        self.onec_thread = None
        self._set_actions_enabled(self.current_summary is not None)

    @Slot(str)
    def on_onec_transfer_failed(self, traceback_text: str) -> None:
        self.send_to_onec_button.setEnabled(True)
        self.onec_status_label.setText("Отправка в 1С завершилась ошибкой")
        self.statusBar().showMessage("Ошибка обмена с 1С")
        self._append_log(traceback_text)
        QMessageBox.critical(
            self,
            "Ошибка обмена с 1С",
            "Во время отправки пакета в 1С произошла ошибка.\n\nПодробности сохранены в журнале.",
        )
        self.onec_worker = None
        self.onec_thread = None
        self._set_actions_enabled(self.current_summary is not None)

    def _load_csv_into_table(
        self,
        csv_path: Path,
        table: QTableView,
        editable: bool = False,
        editable_columns: set[str] | None = None,
    ) -> None:
        model = QStandardItemModel(self)
        if not csv_path.exists():
            table.setModel(model)
            return

        try:
            df = pd.read_csv(csv_path).fillna("")
        except Exception as exc:
            self._append_log(f"Не удалось прочитать CSV {csv_path.name}: {exc}")
            table.setModel(model)
            return

        model.setColumnCount(len(df.columns))
        model.setHorizontalHeaderLabels([str(column) for column in df.columns])

        for row in df.itertuples(index=False):
            items = []
            for column_name, value in zip(df.columns, row):
                item = QStandardItem(str(value))
                item.setEditable(editable and (editable_columns is None or str(column_name) in editable_columns))
                items.append(item)
            model.appendRow(items)

        table.setModel(model)
        table.verticalHeader().setVisible(False)
        table.setCornerButtonEnabled(False)
        table.resizeColumnsToContents()

    def _read_csv_records(self, csv_path: Path) -> list[dict[str, str]]:
        if not csv_path.exists():
            return []
        try:
            return pd.read_csv(csv_path).fillna("").to_dict(orient="records")
        except Exception as exc:
            self._append_log(f"Не удалось прочитать CSV {csv_path.name}: {exc}")
            return []

    def _load_manual_binding_workspace(
        self,
        documents_csv: Path,
        cabinets_csv: Path,
        manual_bindings_csv: Path,
    ) -> None:
        documents = self._read_csv_records(documents_csv)
        cabinets = self._read_csv_records(cabinets_csv)
        existing_rows = {
            str(row.get("Источник", "")).strip(): {str(key): str(value) for key, value in row.items()}
            for row in self._read_csv_records(manual_bindings_csv)
            if str(row.get("Источник", "")).strip()
        }

        rows: list[dict[str, str]] = []
        for document in documents:
            source_name = str(document.get("source_name", "")).strip()
            existing = existing_rows.get(source_name, {})
            rows.append(
                {
                    "Источник": source_name,
                    "НомерДокумента": str(document.get("document_number", "")),
                    "Изделие": str(document.get("equipment_name", "")),
                    "ЗаводскиеНомера": str(document.get("serial_numbers", "")),
                    "ТекущийШкаф": str(document.get("cabinet_name", "")),
                    "ТекущийНомерШкафа": str(document.get("cabinet_inventory_number", "")),
                    "ТекущееОснование": str(document.get("grouping_basis", "")),
                    "ПредлагаемыйЗаказ": str(document.get("explicit_order_code", "") or document.get("order_reference", "")),
                    "Превью": str(document.get("preview_image", "")),
                    "РежимПривязки": existing.get("РежимПривязки", ""),
                    "НазваниеШкафа": existing.get("НазваниеШкафа", ""),
                    "КодКомплекта": existing.get("КодКомплекта", ""),
                    "КодЗаказа": existing.get("КодЗаказа", ""),
                    "НомерШкафа": existing.get("НомерШкафа", ""),
                    "Комментарий": existing.get("Комментарий", ""),
                }
            )

        self.binding_rows_by_source = {row["Источник"]: row for row in rows}
        self._load_binding_table(rows)
        self._populate_binding_tree(documents, cabinets, rows)

    def _load_binding_table(self, rows: list[dict[str, str]]) -> None:
        model = QStandardItemModel(self)
        headers = list(rows[0].keys()) if rows else [
            "Источник",
            "НомерДокумента",
            "Изделие",
            "ЗаводскиеНомера",
            "ТекущийШкаф",
            "ТекущийНомерШкафа",
            "ТекущееОснование",
            "ПредлагаемыйЗаказ",
            "Превью",
            "РежимПривязки",
            "НазваниеШкафа",
            "КодКомплекта",
            "КодЗаказа",
            "НомерШкафа",
            "Комментарий",
        ]
        model.setColumnCount(len(headers))
        model.setHorizontalHeaderLabels(headers)

        editable_columns = {"РежимПривязки", "НазваниеШкафа", "КодКомплекта", "КодЗаказа", "НомерШкафа", "Комментарий"}
        for row in rows:
            items = []
            for header in headers:
                item = QStandardItem(str(row.get(header, "")))
                item.setEditable(header in editable_columns)
                items.append(item)
            model.appendRow(items)

        self.bindings_table.setModel(model)
        self.bindings_table.verticalHeader().setVisible(False)
        self.bindings_table.setCornerButtonEnabled(False)
        self.bindings_table.resizeColumnsToContents()

    @staticmethod
    def _binding_key(name: str, inventory: str, group_reference: str, order_reference: str) -> str:
        if group_reference:
            return f"GROUP::{group_reference}"
        if inventory:
            return f"INV::{inventory}"
        if name:
            return f"NAME::{name}"
        if order_reference:
            return f"ORDER::{order_reference}"
        return "__EMPTY__"

    def _ensure_binding_group_item(
        self,
        groups: dict[str, QTreeWidgetItem],
        *,
        label_name: str,
        inventory: str,
        group_reference: str = "",
        order_reference: str = "",
        grouping_basis: str = "",
        is_unassigned: bool = False,
    ) -> QTreeWidgetItem:
        key = self._binding_key(label_name, inventory, group_reference, order_reference) if not is_unassigned else "__UNASSIGNED__"
        if key in groups:
            return groups[key]

        title = inventory or "Не привязано"
        description = label_name or ("Документы без шкафа" if is_unassigned else "Пользовательский шкаф")
        item = QTreeWidgetItem([title, description])
        item.setExpanded(True)
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        flags = item.flags()
        flags &= ~Qt.ItemFlag.ItemIsDragEnabled
        item.setFlags(flags | Qt.ItemFlag.ItemIsDropEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
        item.setData(
            0,
            Qt.ItemDataRole.UserRole,
            {
                "cabinet_name": label_name,
                "cabinet_inventory_number": inventory,
                "group_reference": group_reference,
                "order_reference": order_reference,
                "grouping_basis": grouping_basis,
                "is_unassigned": is_unassigned,
            },
        )
        self.binding_tree.addTopLevelItem(item)
        groups[key] = item
        return item

    def _binding_target_from_row(
        self,
        row: dict[str, str],
        cabinets_by_reference: dict[str, dict[str, str]],
    ) -> dict[str, str]:
        mode = row.get("РежимПривязки", "").strip()
        target_name = row.get("НазваниеШкафа", "").strip()
        target_inventory = row.get("НомерШкафа", "").strip()
        target_set = row.get("КодКомплекта", "").strip()
        target_order = row.get("КодЗаказа", "").strip()

        if mode == "Оставить отдельно":
            return {"is_unassigned": "1"}

        if target_set and target_set in cabinets_by_reference:
            return cabinets_by_reference[target_set]

        if target_inventory:
            for cabinet in cabinets_by_reference.values():
                if cabinet.get("cabinet_inventory_number", "") == target_inventory:
                    return cabinet

        if target_name:
            for cabinet in cabinets_by_reference.values():
                if cabinet.get("cabinet_name", "") == target_name:
                    return cabinet

        if any([target_name, target_inventory, target_set, target_order]):
            return {
                "cabinet_name": target_name or (f"Комплект {target_set}" if target_set else f"Заказ {target_order}" if target_order else ""),
                "cabinet_inventory_number": target_inventory,
                "group_reference": target_set,
                "order_reference": target_order,
                "grouping_basis": "Ручная привязка пользователя",
            }

        return {}

    def _populate_binding_tree(
        self,
        documents: list[dict[str, str]],
        cabinets: list[dict[str, str]],
        binding_rows: list[dict[str, str]],
    ) -> None:
        self.binding_tree.clear()
        groups: dict[str, QTreeWidgetItem] = {}
        unassigned_item = self._ensure_binding_group_item(
            groups,
            label_name="",
            inventory="Не привязано",
            grouping_basis="Документ пока не распределен по шкафам",
            is_unassigned=True,
        )

        cabinets_by_reference: dict[str, dict[str, str]] = {}
        for cabinet in cabinets:
            cabinet_meta = {
                "cabinet_name": str(cabinet.get("cabinet_name", "")),
                "cabinet_inventory_number": str(cabinet.get("cabinet_inventory_number", "")),
                "group_reference": str(cabinet.get("group_reference", "")),
                "order_reference": str(cabinet.get("order_reference", "")),
                "grouping_basis": str(cabinet.get("grouping_basis", "")),
            }
            if cabinet_meta["group_reference"]:
                cabinets_by_reference[cabinet_meta["group_reference"]] = cabinet_meta
            self._ensure_binding_group_item(
                groups,
                label_name=cabinet_meta["cabinet_name"],
                inventory=cabinet_meta["cabinet_inventory_number"],
                group_reference=cabinet_meta["group_reference"],
                order_reference=cabinet_meta["order_reference"],
                grouping_basis=cabinet_meta["grouping_basis"],
            )

        rows_by_source = {row["Источник"]: row for row in binding_rows}
        for document in documents:
            source_name = str(document.get("source_name", "")).strip()
            current_name = str(document.get("cabinet_name", ""))
            current_inventory = str(document.get("cabinet_inventory_number", ""))
            current_group_reference = str(document.get("set_reference", ""))
            current_order_reference = str(document.get("order_reference", ""))
            current_basis = str(document.get("grouping_basis", ""))
            row = rows_by_source.get(source_name, {})
            target_meta = self._binding_target_from_row(row, cabinets_by_reference)

            if target_meta.get("is_unassigned") == "1":
                parent_item = unassigned_item
            elif target_meta:
                parent_item = self._ensure_binding_group_item(
                    groups,
                    label_name=target_meta.get("cabinet_name", ""),
                    inventory=target_meta.get("cabinet_inventory_number", ""),
                    group_reference=target_meta.get("group_reference", ""),
                    order_reference=target_meta.get("order_reference", ""),
                    grouping_basis=target_meta.get("grouping_basis", ""),
                )
            elif current_name or current_inventory:
                parent_item = self._ensure_binding_group_item(
                    groups,
                    label_name=current_name,
                    inventory=current_inventory,
                    group_reference=current_group_reference,
                    order_reference=current_order_reference,
                    grouping_basis=current_basis,
                )
            else:
                parent_item = unassigned_item

            description_parts = [
                str(document.get("equipment_name", "")),
                str(document.get("document_number", "")),
            ]
            child = QTreeWidgetItem(
                [
                    source_name,
                    " | ".join(part for part in description_parts if part),
                ]
            )
            child.setData(
                0,
                Qt.ItemDataRole.UserRole,
                {
                    "source_name": source_name,
                    "current_cabinet_name": current_name,
                    "current_cabinet_inventory_number": current_inventory,
                    "current_group_reference": current_group_reference,
                    "current_order_reference": current_order_reference,
                },
            )
            flags = child.flags()
            child.setFlags((flags | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled) & ~Qt.ItemFlag.ItemIsDropEnabled)
            parent_item.addChild(child)

        self._refresh_binding_tree_labels()
        self.binding_tree.expandAll()

    def _refresh_binding_tree_labels(self) -> None:
        for index in range(self.binding_tree.topLevelItemCount()):
            item = self.binding_tree.topLevelItem(index)
            meta = item.data(0, Qt.ItemDataRole.UserRole) or {}
            inventory = meta.get("cabinet_inventory_number", "") or ("Не привязано" if meta.get("is_unassigned") else "Шкаф")
            name = meta.get("cabinet_name", "") or "Документы без шкафа"
            item.setText(0, inventory)
            item.setText(1, f"{name} • документов: {item.childCount()}")
            item.setExpanded(True)

    def on_binding_tree_changed(self) -> None:
        self._refresh_binding_tree_labels()

    def sync_binding_tree_selection_to_table(self) -> None:
        current_item = self.binding_tree.currentItem()
        if current_item is None or current_item.parent() is None:
            return
        source_name = str((current_item.data(0, Qt.ItemDataRole.UserRole) or {}).get("source_name", ""))
        model = self.bindings_table.model()
        if model is None:
            return
        for row_index in range(model.rowCount()):
            item = model.item(row_index, 0)
            if item and item.text() == source_name:
                self.bindings_table.selectRow(row_index)
                self.bindings_table.scrollTo(model.index(row_index, 0))
                break

    def _find_tree_document_item(self, source_name: str) -> QTreeWidgetItem | None:
        for group_index in range(self.binding_tree.topLevelItemCount()):
            group_item = self.binding_tree.topLevelItem(group_index)
            for child_index in range(group_item.childCount()):
                child = group_item.child(child_index)
                child_meta = child.data(0, Qt.ItemDataRole.UserRole) or {}
                if str(child_meta.get("source_name", "")) == source_name:
                    return child
        return None

    def _selected_group_item(self) -> QTreeWidgetItem | None:
        current = self.binding_tree.currentItem()
        if current is None:
            return None
        return current if current.parent() is None else current.parent()

    def _selected_table_source_name(self) -> str:
        model = self.bindings_table.model()
        selection_model = self.bindings_table.selectionModel()
        if model is None or selection_model is None or not selection_model.hasSelection():
            return ""
        row_index = selection_model.currentIndex().row()
        if row_index < 0:
            selected_rows = selection_model.selectedRows()
            if not selected_rows:
                return ""
            row_index = selected_rows[0].row()
        item = model.item(row_index, 0)
        return item.text().strip() if item else ""

    def _move_document_item_to_group(self, source_name: str, target_group: QTreeWidgetItem) -> bool:
        document_item = self._find_tree_document_item(source_name)
        if document_item is None or document_item.parent() is None:
            return False
        source_group = document_item.parent()
        if source_group is target_group:
            return True

        moved_item = source_group.takeChild(source_group.indexOfChild(document_item))
        target_group.addChild(moved_item)
        source_group.setExpanded(True)
        target_group.setExpanded(True)
        self.binding_tree.setCurrentItem(moved_item)
        self.binding_tree.scrollToItem(moved_item)
        self.on_binding_tree_changed()
        return True

    def move_selected_table_document_to_selected_group(self) -> None:
        source_name = self._selected_table_source_name()
        if not source_name:
            QMessageBox.information(self, "Документ не выбран", "Сначала выберите документ в нижней таблице.")
            return

        target_group = self._selected_group_item()
        if target_group is None:
            QMessageBox.information(self, "Шкаф не выбран", "Сначала выберите шкаф в верхнем дереве.")
            return

        if not self._move_document_item_to_group(source_name, target_group):
            QMessageBox.warning(self, "Перенос не выполнен", "Не удалось найти выбранный документ в дереве привязки.")
            return

        self._append_log(f"Документ '{source_name}' перенесен в группу '{target_group.text(0)}'")
        self.statusBar().showMessage("Документ перенесен в выбранный шкаф")

    def move_selected_table_document_to_unassigned(self) -> None:
        source_name = self._selected_table_source_name()
        if not source_name:
            QMessageBox.information(self, "Документ не выбран", "Сначала выберите документ в нижней таблице.")
            return

        unassigned_group = self.binding_tree.topLevelItem(0) if self.binding_tree.topLevelItemCount() else None
        if unassigned_group is None:
            return

        if not self._move_document_item_to_group(source_name, unassigned_group):
            QMessageBox.warning(self, "Перенос не выполнен", "Не удалось найти выбранный документ в дереве привязки.")
            return

        self._append_log(f"Документ '{source_name}' возвращен в группу 'Не привязано'")
        self.statusBar().showMessage("Документ отмечен как отдельная позиция")

    def create_manual_cabinet(self) -> None:
        name, ok = QInputDialog.getText(self, "Новый шкаф", "Название шкафа")
        if not ok or not name.strip():
            return

        inventory, _ = QInputDialog.getText(
            self,
            "Новый шкаф",
            "Инвентарный номер шкафа",
            text=f"CAB-MANUAL-{self.binding_tree.topLevelItemCount():03d}",
        )
        set_code, _ = QInputDialog.getText(self, "Новый шкаф", "Код комплекта / групповой признак (необязательно)")
        order_code, _ = QInputDialog.getText(self, "Новый шкаф", "Код заказа (необязательно)")

        groups: dict[str, QTreeWidgetItem] = {}
        for index in range(self.binding_tree.topLevelItemCount()):
            item = self.binding_tree.topLevelItem(index)
            meta = item.data(0, Qt.ItemDataRole.UserRole) or {}
            groups[self._binding_key(
                meta.get("cabinet_name", ""),
                meta.get("cabinet_inventory_number", ""),
                meta.get("group_reference", ""),
                meta.get("order_reference", ""),
            ) if not meta.get("is_unassigned") else "__UNASSIGNED__"] = item

        created = self._ensure_binding_group_item(
            groups,
            label_name=name.strip(),
            inventory=inventory.strip(),
            group_reference=set_code.strip(),
            order_reference=order_code.strip(),
            grouping_basis="Пользовательский шкаф",
        )
        self._refresh_binding_tree_labels()
        self.binding_tree.setCurrentItem(created)

    def save_manual_bindings(self) -> None:
        if not self.manual_bindings_path:
            return

        model = self.bindings_table.model()
        if model is None:
            return

        headers = [str(model.headerData(column, Qt.Orientation.Horizontal)) for column in range(model.columnCount())]
        rows_by_source: dict[str, dict[str, str]] = {}
        for row_index in range(model.rowCount()):
            row_data: dict[str, str] = {}
            for column_index, header in enumerate(headers):
                item = model.item(row_index, column_index)
                row_data[header] = item.text() if item else ""
            source_name = row_data.get("Источник", "").strip()
            if source_name:
                rows_by_source[source_name] = row_data

        for group_index in range(self.binding_tree.topLevelItemCount()):
            group_item = self.binding_tree.topLevelItem(group_index)
            meta = group_item.data(0, Qt.ItemDataRole.UserRole) or {}
            for child_index in range(group_item.childCount()):
                child = group_item.child(child_index)
                child_meta = child.data(0, Qt.ItemDataRole.UserRole) or {}
                source_name = str(child_meta.get("source_name", ""))
                row = rows_by_source.get(source_name)
                if row is None:
                    continue

                current_name = str(child_meta.get("current_cabinet_name", ""))
                current_inventory = str(child_meta.get("current_cabinet_inventory_number", ""))
                current_group_reference = str(child_meta.get("current_group_reference", ""))
                current_order_reference = str(child_meta.get("current_order_reference", ""))
                has_manual_target = any(
                    row.get(column, "").strip()
                    for column in ("НазваниеШкафа", "КодКомплекта", "КодЗаказа", "НомерШкафа")
                )

                if meta.get("is_unassigned"):
                    if any([current_name, current_inventory, current_group_reference, current_order_reference]):
                        row["РежимПривязки"] = "Оставить отдельно"
                        row["НазваниеШкафа"] = ""
                        row["КодКомплекта"] = ""
                        row["КодЗаказа"] = ""
                        row["НомерШкафа"] = ""
                    elif not has_manual_target:
                        row["РежимПривязки"] = ""
                    continue

                target_name = str(meta.get("cabinet_name", ""))
                target_inventory = str(meta.get("cabinet_inventory_number", ""))
                target_group_reference = str(meta.get("group_reference", ""))
                target_order_reference = str(meta.get("order_reference", ""))

                row["РежимПривязки"] = "Шкаф"
                row["НазваниеШкафа"] = target_name if not target_group_reference and not target_order_reference else ""
                row["КодКомплекта"] = target_group_reference
                row["КодЗаказа"] = target_order_reference if not target_group_reference else ""
                row["НомерШкафа"] = target_inventory if not target_group_reference and not target_order_reference else ""

        rows = [rows_by_source[source] for source in sorted(rows_by_source)]
        pd.DataFrame(rows, columns=headers).to_csv(self.manual_bindings_path, index=False)
        self.binding_rows_by_source = {row["Источник"]: row for row in rows}
        self._load_binding_table(rows)
        self._append_log(f"Ручные привязки сохранены: {self.manual_bindings_path}")
        self.statusBar().showMessage("Ручные привязки сохранены")

    def apply_manual_bindings_and_refresh(self) -> None:
        self.save_manual_bindings()
        self._append_log("Запускается повторная обработка с учетом ручных привязок")
        self.start_processing()

    def open_summary_path(self, key: str) -> None:
        if not self.current_summary:
            return

        target = self.current_summary.get(key)
        if not target:
            return

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


def main() -> None:
    QApplication.setOrganizationName("DocumentAI")
    QApplication.setApplicationName("DocumentExtractor")

    app = QApplication(sys.argv)
    if APP_ICON_PATH:
        app.setWindowIcon(QIcon(str(APP_ICON_PATH)))
    window = PassportAutomationWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
