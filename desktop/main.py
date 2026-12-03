from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QInputDialog, QPushButton, QPlainTextEdit, QProgressBar, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget, QSpinBox
)

API = "http://127.0.0.1:8000"
ADMIN_TOKEN = ""
PLUGINS = {
    "Info Box": "info_box", "Quest": "quest", "Calendar & Clock": "calendar",
    "Dice Events": "dice", "Texting": "texting", "Character Diary": "diary",
    "Tier List": "tier_list", "Event Cuts": "event_cuts", "Endings": "endings"
}


def call_api(path, method="GET", data=None, params=None):
    try:
        headers = {"Authorization": "Bearer " + ADMIN_TOKEN} if ADMIN_TOKEN else {}
        response = httpx.request(method, API + path, json=data, params=params, headers=headers, timeout=30)
        if response.status_code == 204:
            return None
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        try:
            reason = error.response.json().get("detail", error.response.text)
        except ValueError:
            reason = error.response.text
        raise RuntimeError(str(reason)) from error
    except httpx.HTTPError as error:
        raise RuntimeError("The LORE backend is unavailable. Restart the application.") from error


def record_dialog(parent, title, fields):
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(500)
    layout = QVBoxLayout(dialog)
    form = QFormLayout()
    widgets = {}
    for key, label, value, kind in fields:
        if kind == "text":
            widget = QLineEdit(str(value))
        elif kind == "number":
            widget = QSpinBox()
            widget.setRange(0, 100000)
            widget.setValue(int(value or 0))
        else:
            widget = QPlainTextEdit()
            widget.setPlainText(str(value))
            widget.setMinimumHeight(75)
            widget.setMaximumHeight(150)
        widgets[key] = widget
        form.addRow(label, widget)
    layout.addLayout(form)
    actions = QHBoxLayout()
    actions.addStretch()
    cancel, save = QPushButton("Cancel"), QPushButton("Save")
    cancel.clicked.connect(dialog.reject)
    save.clicked.connect(dialog.accept)
    actions.addWidget(cancel)
    actions.addWidget(save)
    layout.addLayout(actions)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    result = {}
    for key, widget in widgets.items():
        result[key] = widget.text().strip() if isinstance(widget, QLineEdit) else widget.value() if isinstance(widget, QSpinBox) else widget.toPlainText()
    return result


class StreamWorker(QThread):
    token = Signal(str)
    reset = Signal()
    complete = Signal(str)
    failed = Signal(str)

    def __init__(self, chat_id, model, content=None, regenerate=False):
        super().__init__()
        self.chat_id, self.model, self.content = chat_id, model, content
        self.regenerate = regenerate
        self.cancelled = False

    def stop(self):
        self.cancelled = True

    def run(self):
        path = f"/api/chats/{self.chat_id}/regenerate" if self.regenerate else f"/api/chats/{self.chat_id}/messages/stream"
        payload = {"model": self.model} if self.regenerate else {"content": self.content, "model": self.model}
        result = []
        try:
            with httpx.Client(timeout=None) as client:
                with client.stream("POST", API + path, json=payload) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if self.cancelled:
                            break
                        if not line or not line.startswith("data: "):
                            continue
                        event = json.loads(line[6:])
                        if event.get("reset"):
                            result.clear()
                            self.reset.emit()
                        if event.get("token"):
                            result.append(event["token"])
                            self.token.emit(event["token"])
                        if event.get("error"):
                            raise RuntimeError(event["error"])
            self.complete.emit("".join(result))
        except Exception as error:
            self.failed.emit(str(error))


class ImportWorker(QThread):
    complete = Signal(str)
    failed = Signal(str)

    def __init__(self, path, tag):
        super().__init__()
        self.path, self.tag = path, tag

    def run(self):
        try:
            response = httpx.post(API + "/api/ollama/import", json={
                "gguf_path": self.path, "model_tag": self.tag
            }, timeout=None)
            if response.is_error:
                raise RuntimeError(response.json().get("detail", response.text))
            self.complete.emit(response.json().get("model", self.tag))
        except Exception as error:
            self.failed.emit(str(error))


class LoreWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LORE Chat")
        self.resize(1240, 820)
        self.setMinimumSize(900, 600)
        self.plot = None
        self.overview = {}
        self.sections = {}
        self.chat = None
        self.models = []
        self.model_config = {}
        self.stream = None
        self.importer = None
        self.stream_start_position = 0
        self.show_archived_chats = False
        self.local_providers = []
        self.setStyleSheet("""
            QWidget { background:#111016; color:#eeeaf5; font-family:'Segoe UI'; font-size:13px; }
            QWidget#sidebar { background:#15131b; border-right:1px solid #302b3a; }
            QLabel#brand { color:#b79cff; font-size:20px; font-weight:800; letter-spacing:3px; }
            QLabel#pageTitle { font-size:26px; font-weight:750; }
            QLabel#muted { color:#a59dad; }
            QPushButton { background:#292433; color:#e7e0ef; border:1px solid #42394e; border-radius:8px; padding:9px 13px; }
            QPushButton:hover { border-color:#a88bff; }
            QPushButton#primary { background:#8261d2; border:0; color:white; font-weight:700; }
            QPushButton#danger { background:#2b1d25; border:1px solid #70404b; color:#e5aab5; }
            QPushButton#nav:checked { background:#2c2538; border-left:2px solid #b092ff; color:white; text-align:left; }
            QLineEdit,QPlainTextEdit,QComboBox,QSpinBox,QListWidget { background:#1b1822; color:#f0edf5; border:1px solid #3b3445; border-radius:8px; padding:8px; selection-background-color:#7656bd; }
            QTabWidget::pane { border:1px solid #393241; border-radius:9px; }
            QTabBar::tab { background:#1c1923; color:#aaa1b5; border:1px solid #393241; padding:10px 13px; border-top-left-radius:7px; border-top-right-radius:7px; }
            QTabBar::tab:selected { background:#30283d; color:#dfd2ff; }
        """)
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(205)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(16, 24, 16, 18)
        brand = QLabel("LORE CHAT")
        brand.setObjectName("brand")
        side.addWidget(brand)
        side.addSpacing(20)
        self.nav = {}
        for label, key in [("Home","home"),("Create","creator"),("Chats","chats"),("Library","library"),("Settings","settings")]:
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, name=key: self.show_page(name))
            side.addWidget(button)
            self.nav[key] = button
        side.addStretch()
        self.runtime = QLabel("Starting local API…")
        self.runtime.setObjectName("muted")
        self.runtime.setWordWrap(True)
        side.addWidget(self.runtime)
        outer.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self._build_home()
        self._build_library()
        self._build_creator()
        self._build_chats()
        self._build_chat()
        self._build_settings()
        self.setCentralWidget(root)
        self.show_page("home")
        self.refresh()

    def _page(self, name, title, subtitle=""):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(25, 22, 25, 24)
        heading = QLabel(title)
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        if subtitle:
            note = QLabel(subtitle)
            note.setObjectName("muted")
            note.setWordWrap(True)
            layout.addWidget(note)
        self.stack.addWidget(page)
        setattr(self, name + "_page", page)
        return layout

    def show_page(self, name):
        self.stack.setCurrentWidget(getattr(self, name + "_page"))
        for key, button in self.nav.items():
            button.setChecked(key == name)
        if name == "chats":
            self.load_chats()
        if name == "library":
            self.load_plots(self.library)

    def refresh(self):
        self.load_plots(self.home_plots)
        self.load_models()

    def _build_home(self):
        layout = self._page("home", "Your stories, in one place.", "A local storytelling studio. Your characters and conversations stay on this computer.")
        banner = QLabel("YOUR WORLD. YOUR CHARACTERS. YOUR STORIES.")
        banner.setStyleSheet("color:#b79cff;font-size:16px;font-weight:700;padding:18px;border:1px solid #403650;border-radius:10px;background:#1e1a27;")
        layout.addWidget(banner)
        actions = QHBoxLayout()
        new = QPushButton("＋ Create Plot")
        new.setObjectName("primary")
        new.clicked.connect(self.create_plot)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(new)
        actions.addWidget(refresh)
        actions.addStretch()
        layout.addLayout(actions)
        self.home_plots = QListWidget()
        self.home_plots.itemDoubleClicked.connect(lambda item: self.open_creator(item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.home_plots, 1)
        row = QHBoxLayout()
        edit = QPushButton("Open Creator")
        edit.clicked.connect(self.edit_home_plot)
        start = QPushButton("Start Story")
        start.setObjectName("primary")
        start.clicked.connect(self.start_home_story)
        row.addWidget(edit)
        row.addWidget(start)
        row.addStretch()
        layout.addLayout(row)

    def _build_library(self):
        layout = self._page("library", "World Library", "Reusable fictional worlds saved in your local LORE database.")
        self.library = QListWidget()
        self.library.itemDoubleClicked.connect(lambda item: self.open_creator(item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.library, 1)
        row = QHBoxLayout()
        edit = QPushButton("Edit Plot")
        edit.clicked.connect(lambda: self.open_creator(self._selected_id(self.library)) if self._selected_id(self.library) else None)
        start = QPushButton("Start Story")
        start.setObjectName("primary")
        start.clicked.connect(lambda: self.start_story(self._selected_id(self.library)) if self._selected_id(self.library) else None)
        row.addWidget(edit)
        row.addWidget(start)
        row.addStretch()
        layout.addLayout(row)

    def _build_creator(self):
        layout = self._page("creator", "Plot Creator", "Prompt · Sourcebook · Style · Plugins · Episode · About · Setup")
        row = QHBoxLayout()
        self.creator_title = QLabel("No Plot selected")
        self.creator_title.setStyleSheet("color:#d9c9fa;font-size:17px;font-weight:700;")
        row.addWidget(self.creator_title)
        row.addStretch()
        back = QPushButton("← Library")
        back.clicked.connect(lambda: self.show_page("library"))
        start = QPushButton("Start Story")
        start.setObjectName("primary")
        start.clicked.connect(self.start_creator_story)
        row.addWidget(back)
        row.addWidget(start)
        layout.addLayout(row)
        self.tabs = QTabWidget()
        self._build_prompt_tab()
        self._build_sourcebook_tab()
        self._build_style_tab()
        self._build_plugins_tab()
        self._build_episode_tab()
        self._build_about_tab()
        self._build_setup_tab()
        layout.addWidget(self.tabs, 1)

    def _build_prompt_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.plot_title = QLineEdit()
        self.plot_title.setMaxLength(45)
        self.plot_description = QPlainTextEdit()
        self.plot_description.setMaximumHeight(75)
        self.plot_prompt = QPlainTextEdit()
        form = QFormLayout()
        form.addRow("Plot title (45)", self.plot_title)
        form.addRow("Description", self.plot_description)
        form.addRow("Main Prompt (5,400)", self.plot_prompt)
        layout.addLayout(form)
        save = QPushButton("Save Prompt")
        save.clicked.connect(self.save_plot_prompt)
        layout.addWidget(save)
        columns = QHBoxLayout()
        self.characters = QListWidget()
        self.profiles = QListWidget()
        char_col = QVBoxLayout()
        char_col.addWidget(QLabel("Character Profiles (max 10)"))
        char_col.addWidget(self.characters, 1)
        char_actions = QHBoxLayout()
        for label, callback in [("Add",self.add_character),("Edit",self.edit_character),("Delete",self.delete_character)]:
            button = QPushButton(label)
            if label == "Delete": button.setObjectName("danger")
            button.clicked.connect(callback)
            char_actions.addWidget(button)
        char_col.addLayout(char_actions)
        profile_col = QVBoxLayout()
        profile_col.addWidget(QLabel("Player Chat Profiles (max 5)"))
        profile_col.addWidget(self.profiles, 1)
        profile_actions = QHBoxLayout()
        for label, callback in [("Add",self.add_profile),("Edit",self.edit_profile),("Delete",self.delete_profile)]:
            button = QPushButton(label)
            if label == "Delete": button.setObjectName("danger")
            button.clicked.connect(callback)
            profile_actions.addWidget(button)
        profile_col.addLayout(profile_actions)
        columns.addLayout(char_col, 1)
        columns.addLayout(profile_col, 1)
        layout.addLayout(columns, 1)
        self.tabs.addTab(tab, "PROMPT")

    def _build_sourcebook_tab(self):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        left = QVBoxLayout()
        left.addWidget(QLabel("Sourcebooks"))
        self.sourcebooks = QListWidget()
        self.sourcebooks.currentItemChanged.connect(self.load_entries)
        left.addWidget(self.sourcebooks, 1)
        add = QPushButton("＋ New Sourcebook")
        add.clicked.connect(self.add_sourcebook)
        left.addWidget(add)
        layout.addLayout(left, 1)
        right = QVBoxLayout()
        right.addWidget(QLabel("Entries (up to five keywords)"))
        self.entries = QListWidget()
        right.addWidget(self.entries, 1)
        actions = QHBoxLayout()
        add_entry = QPushButton("Add Entry")
        add_entry.clicked.connect(self.add_entry)
        delete = QPushButton("Delete Entry")
        delete.setObjectName("danger")
        delete.clicked.connect(self.delete_entry)
        actions.addWidget(add_entry)
        actions.addWidget(delete)
        right.addLayout(actions)
        layout.addLayout(right, 2)
        self.tabs.addTab(tab, "SOURCEBOOK")

    def _build_style_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        self.style = {}
        options = {
            "preset":["Custom","Psychological Romance Novel","Hard-Boiled Noir","Warm Youth Story","Cinematic Action","Epic Fantasy","Light Novel","Psychological Horror"],
            "point_of_view":["first","second","third"],"tense":["past","present"],
            "response_length":["short","medium","long","auto"],"balance":["dialogue","balanced","description"],
            "speed":["slow","natural","fast"],"difficulty":["Easy","Normal","Hard","Extreme"]
        }
        form = QFormLayout()
        for key, values in options.items():
            widget = QComboBox()
            widget.addItems(values)
            self.style[key] = widget
            form.addRow(key.replace("_"," ").title(), widget)
        for key in ["description_density","emotional_intensity","npc_initiative","plot_twist_frequency","relationship_progression","event_frequency","internal_monologue"]:
            widget = QSpinBox()
            widget.setRange(1,5)
            widget.setValue(3)
            self.style[key] = widget
            form.addRow(key.replace("_"," ").title(), widget)
        self.atmosphere = {}
        atmosphere = QHBoxLayout()
        for name in ["Romance","Comfort","Serious","Yandere","Fantasy","Action","Mystery","Horror","Comedy","Drama","Slice of Life","Adventure"]:
            check=QCheckBox(name)
            self.atmosphere[name]=check
            atmosphere.addWidget(check)
        wrap=QWidget()
        wrap.setLayout(atmosphere)
        form.addRow("Atmosphere (max two)",wrap)
        layout.addLayout(form)
        save=QPushButton("Save Style")
        save.clicked.connect(self.save_style)
        layout.addWidget(save)
        layout.addStretch()
        self.tabs.addTab(tab,"STYLE")

    def _build_plugins_tab(self):
        tab=QWidget()
        layout=QVBoxLayout(tab)
        layout.addWidget(QLabel("Enable optional runtime systems per Plot."))
        self.plugins={}
        for label,key in [("Info Box","info_box"),("Quest","quest"),("Calendar & Clock","calendar"),("Dice Events","dice"),("Texting","texting"),("Character Diary","diary"),("Tier List","tier_list"),("Event Cuts","event_cuts"),("Endings","endings")]:
            check=QCheckBox(label)
            self.plugins[key]=check
            layout.addWidget(check)
        save=QPushButton("Save Plugins")
        save.clicked.connect(self.save_plugins)
        layout.addWidget(save)
        layout.addStretch()
        self.tabs.addTab(tab,"PLUGINS")

    def _build_episode_tab(self):
        tab=QWidget()
        layout=QHBoxLayout(tab)
        self.episodes=QListWidget()
        layout.addWidget(self.episodes,1)
        actions=QVBoxLayout()
        for label,callback in [("Add",self.add_episode),("Edit",self.edit_episode),("Delete",self.delete_episode),("Set Default",self.set_default_episode)]:
            button=QPushButton(label)
            if label=="Delete":button.setObjectName("danger")
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.tabs.addTab(tab,"EPISODE")

    def _build_about_tab(self):
        tab=QWidget()
        layout=QVBoxLayout(tab)
        self.about={}
        for key,label,kind in [("title","Public title","text"),("description","Description","multi"),("genre","Genre","text"),("tags","Tags (comma-separated)","text"),("cover_image","Local cover image URL","text"),("credits","Credits","multi")]:
            widget=QLineEdit() if kind=="text" else QPlainTextEdit()
            if isinstance(widget,QPlainTextEdit):widget.setMaximumHeight(90)
            self.about[key]=widget
            layout.addWidget(QLabel(label))
            layout.addWidget(widget)
        self.visibility=QComboBox()
        self.visibility.addItems(["private","local"])
        layout.addWidget(self.visibility)
        save=QPushButton("Save About")
        save.clicked.connect(self.save_about)
        layout.addWidget(save)
        layout.addStretch()
        self.tabs.addTab(tab,"ABOUT")

    def _build_setup_tab(self):
        tab=QWidget()
        layout=QFormLayout(tab)
        self.setup_model=QComboBox()
        self.setup_profile=QComboBox()
        self.setup_episode=QComboBox()
        self.setup_context=QComboBox()
        self.setup_context.addItems(["4096","8192"])
        self.setup_date=QLineEdit()
        self.setup_time=QLineEdit()
        self.setup_start=QComboBox()
        self.setup_start.addItems(["episode","choose","blank"])
        for label,widget in [("Default model",self.setup_model),("Default Chat Profile",self.setup_profile),("Default Episode",self.setup_episode),("Context",self.setup_context),("Starting date",self.setup_date),("Starting time",self.setup_time),("Startup behavior",self.setup_start)]:
            layout.addRow(label,widget)
        save=QPushButton("Save Setup")
        save.clicked.connect(self.save_setup)
        layout.addRow(save)
        self.tabs.addTab(tab,"SETUP")

    def _build_chats(self):
        layout=self._page("chats","Conversations","Continue your locally saved stories.")
        row=QHBoxLayout()
        self.chat_list=QListWidget()
        self.chat_list.itemDoubleClicked.connect(lambda item:self.open_chat(item.data(Qt.ItemDataRole.UserRole)))
        row.addWidget(self.chat_list,1)
        actions=QVBoxLayout()
        for label,callback in [("Open",self.open_selected_chat),("Rename",self.rename_chat),("Archive / Restore",self.archive_chat),("Delete",self.delete_chat),("Refresh",self.load_chats)]:
            button=QPushButton(label)
            if label=="Delete":button.setObjectName("danger")
            if label=="Archive / Restore":self.archive_button=button
            button.clicked.connect(callback)
            actions.addWidget(button)
        self.archive_toggle=QPushButton("Show archived")
        self.archive_toggle.clicked.connect(self.toggle_archived_chats)
        actions.addWidget(self.archive_toggle)
        actions.addStretch()
        row.addLayout(actions)
        layout.addLayout(row,1)

    def _build_chat(self):
        layout=self._page("chat","Active Story","Streaming local AI · persistent messages · user-controlled character actions")
        row=QHBoxLayout()
        self.chat_title=QLabel("No conversation selected")
        self.chat_title.setStyleSheet("font-size:17px;font-weight:700;color:#d9c9fa")
        row.addWidget(self.chat_title)
        row.addStretch()
        self.chat_model=QComboBox()
        row.addWidget(QLabel("Model"))
        row.addWidget(self.chat_model)
        layout.addLayout(row)
        chat_content=QHBoxLayout()
        self.chat_log=QPlainTextEdit()
        self.chat_log.setReadOnly(True)
        chat_content.addWidget(self.chat_log,4)
        roster_column=QVBoxLayout()
        roster_column.addWidget(QLabel("Character Profiles"))
        self.chat_roster=QListWidget()
        self.chat_roster.setMaximumWidth(285)
        self.chat_roster.setToolTip("NPC profiles registered in this Plot. The active speaker is highlighted.")
        roster_column.addWidget(self.chat_roster,1)
        chat_content.addLayout(roster_column,1)
        layout.addLayout(chat_content,1)
        self.chat_status=QLabel("Ready")
        self.chat_status.setObjectName("muted")
        layout.addWidget(self.chat_status)
        self.chat_input=QPlainTextEdit()
        self.chat_input.setPlaceholderText("Write what your character says or does…")
        self.chat_input.setMaximumHeight(90)
        layout.addWidget(self.chat_input)
        actions=QHBoxLayout()
        for label,callback in [("Send",self.send_message),("Regenerate",self.regenerate),("Stop",self.stop_generation),("Export",self.export_chat),("Memory",self.memory_dashboard)]:
            button=QPushButton(label)
            if label=="Send":button.setObjectName("primary");self.send_button=button
            if label=="Stop":self.stop_button=button
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

    def _build_settings(self):
        layout=self._page("settings","Settings & Runtime","Connect multiple AI engines running locally on this computer. Cloud endpoints are blocked.")
        self.ollama_status=QLabel("Checking local AI engines…")
        self.ollama_status.setObjectName("muted")
        layout.addWidget(self.ollama_status)
        refresh=QPushButton("Refresh Models")
        refresh.clicked.connect(self.load_models)
        layout.addWidget(refresh)
        self.admin_auth_status=QLabel("Checking administrator access…")
        self.admin_auth_status.setObjectName("muted")
        layout.addWidget(self.admin_auth_status)
        auth_row=QHBoxLayout()
        self.admin_password=QLineEdit()
        self.admin_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.admin_password.setPlaceholderText("Create a password (first run) or enter administrator password")
        self.admin_password.setMaxLength(128)
        self.admin_unlock=QPushButton("Unlock Admin")
        self.admin_unlock.setObjectName("primary")
        self.admin_unlock.clicked.connect(self.unlock_admin)
        auth_row.addWidget(self.admin_password,1)
        auth_row.addWidget(self.admin_unlock)
        layout.addLayout(auth_row)
        self.admin_panel=QWidget()
        self.admin_panel.setVisible(False)
        admin_layout=QVBoxLayout(self.admin_panel)
        admin_layout.setContentsMargins(0,12,0,0)
        admin_header=QHBoxLayout()
        admin_header.addWidget(QLabel("RESTRICTED ADMINISTRATOR TOOLS"))
        admin_header.addStretch()
        admin_logout=QPushButton("Lock Admin Panel")
        admin_logout.clicked.connect(self.lock_admin)
        admin_header.addWidget(admin_logout)
        admin_layout.addLayout(admin_header)
        provider_form=QFormLayout()
        self.provider_list=QComboBox()
        self.provider_list.addItem("Select local engine","")
        self.provider_list.currentIndexChanged.connect(self.load_provider_form)
        self.provider_preset=QComboBox()
        for label,value in [
            ("Custom local server","custom"),
            ("Ollama · 11434","ollama"),
            ("LM Studio · 1234","lmstudio"),
            ("Jan · 1337","jan"),
            ("llama.cpp server · 8080","llamacpp"),
        ]:
            self.provider_preset.addItem(label,value)
        self.provider_preset.currentIndexChanged.connect(self.apply_provider_preset)
        self.provider_name=QLineEdit()
        self.provider_type=QComboBox()
        self.provider_type.addItem("Ollama native API","ollama")
        self.provider_type.addItem("OpenAI-compatible local API","openai_compatible")
        self.provider_url=QLineEdit("http://127.0.0.1:1234/v1")
        self.provider_key=QLineEdit()
        self.provider_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.provider_key.setPlaceholderText("Optional local token")
        provider_form.addRow("Saved local engines",self.provider_list)
        provider_form.addRow("Quick setup",self.provider_preset)
        provider_form.addRow("Connection name",self.provider_name)
        provider_form.addRow("API type",self.provider_type)
        provider_form.addRow("Local server URL",self.provider_url)
        provider_form.addRow("Local API token",self.provider_key)
        admin_layout.addWidget(QLabel("Local AI Engine Connections"))
        admin_layout.addLayout(provider_form)
        provider_actions=QHBoxLayout()
        new_provider=QPushButton("New")
        new_provider.clicked.connect(self.reset_provider_form)
        save_provider=QPushButton("Save Engine")
        save_provider.setObjectName("primary")
        save_provider.clicked.connect(self.save_local_provider)
        test_provider=QPushButton("Test Connection")
        test_provider.clicked.connect(self.test_local_provider)
        delete_provider=QPushButton("Remove")
        delete_provider.setObjectName("danger")
        delete_provider.clicked.connect(self.delete_local_provider)
        for button in (new_provider,save_provider,test_provider,delete_provider):
            provider_actions.addWidget(button)
        admin_layout.addLayout(provider_actions)
        self.provider_feedback=QLabel("Only loopback addresses on this computer are accepted.")
        self.provider_feedback.setObjectName("muted")
        self.provider_feedback.setWordWrap(True)
        admin_layout.addWidget(self.provider_feedback)
        form=QFormLayout()
        self.primary_model=QComboBox()
        self.utility_model=QComboBox()
        self.context_setting=QComboBox()
        self.context_setting.addItems(["4096","8192"])
        form.addRow("Primary Story Model",self.primary_model)
        form.addRow("Utility Model",self.utility_model)
        form.addRow("Default Context",self.context_setting)
        admin_layout.addLayout(form)
        save=QPushButton("Save Model Slots")
        save.clicked.connect(self.save_model_settings)
        admin_layout.addWidget(save)
        path_row=QHBoxLayout()
        self.model_path=QLineEdit()
        self.model_path.setPlaceholderText("Existing GGUF path…")
        browse=QPushButton("Browse")
        browse.clicked.connect(self.browse_model)
        path_row.addWidget(self.model_path,1)
        path_row.addWidget(browse)
        admin_layout.addWidget(QLabel("Import an existing GGUF model"))
        admin_layout.addLayout(path_row)
        tag_row=QHBoxLayout()
        self.model_tag=QLineEdit("qwen3-4b-lore")
        import_button=QPushButton("Import Model")
        import_button.setObjectName("primary")
        import_button.clicked.connect(self.import_model)
        tag_row.addWidget(QLabel("Ollama tag"))
        tag_row.addWidget(self.model_tag)
        tag_row.addWidget(import_button)
        admin_layout.addLayout(tag_row)
        self.import_progress=QProgressBar()
        self.import_progress.setRange(0,0)
        self.import_progress.hide()
        admin_layout.addWidget(self.import_progress)
        admin_layout.addStretch()
        layout.addWidget(self.admin_panel)

    def refresh_admin_status(self):
        global ADMIN_TOKEN
        try:
            status=call_api("/api/admin/status")
            authenticated=bool(status.get("authenticated") and ADMIN_TOKEN)
            if not authenticated and ADMIN_TOKEN:
                ADMIN_TOKEN = ""
            configured=bool(status.get("configured"))
            self.admin_panel.setVisible(authenticated)
            self.admin_password.setVisible(not authenticated)
            self.admin_unlock.setVisible(not authenticated)
            self.admin_unlock.setText("Unlock Admin" if configured else "Create Admin Password")
            self.admin_auth_status.setText(
                "Administrator panel unlocked."
                if authenticated else
                "Administrator password is not set. Create one now (12+ characters)."
                if not configured else
                "Restricted settings are locked. Enter the administrator password."
            )
        except Exception as error:
            self.admin_auth_status.setText(str(error))

    def unlock_admin(self):
        global ADMIN_TOKEN
        password=self.admin_password.text()
        if not password:
            return QMessageBox.warning(self,"LORE Chat","Enter an administrator password.")
        try:
            status=call_api("/api/admin/status")
            if not status.get("configured"):
                call_api("/api/admin/setup","POST",{"password":password})
            session=call_api("/api/admin/login","POST",{"password":password})
            ADMIN_TOKEN=session["token"]
            self.admin_password.clear()
            self.refresh_admin_status()
            self.refresh_local_providers()
            self.load_models()
        except Exception as error:
            QMessageBox.warning(self,"LORE Chat",str(error))

    def lock_admin(self):
        global ADMIN_TOKEN
        try:
            if ADMIN_TOKEN:
                call_api("/api/admin/logout","POST",{})
        except Exception:
            pass
        ADMIN_TOKEN=""
        self.admin_panel.setVisible(False)
        self.admin_password.setVisible(True)
        self.admin_unlock.setVisible(True)
        self.admin_auth_status.setText("Administrator panel locked.")
        self.admin_unlock.setText("Unlock Admin")

    def reset_provider_form(self):
        self.provider_list.blockSignals(True)
        self.provider_list.setCurrentIndex(0)
        self.provider_list.blockSignals(False)
        self.provider_preset.setCurrentIndex(0)
        self.provider_name.clear()
        self.provider_type.setCurrentIndex(1)
        self.provider_url.setText("http://127.0.0.1:1234/v1")
        self.provider_key.clear()
        self.provider_key.setPlaceholderText("Optional local token")
        self.provider_feedback.setText("Enter the address of a local model server.")

    def apply_provider_preset(self):
        preset=self.provider_preset.currentData()
        values={
            "ollama":("Ollama","ollama","http://127.0.0.1:11434"),
            "lmstudio":("LM Studio","openai_compatible","http://127.0.0.1:1234/v1"),
            "jan":("Jan","openai_compatible","http://127.0.0.1:1337/v1"),
            "llamacpp":("llama.cpp server","openai_compatible","http://127.0.0.1:8080/v1"),
            "custom":("Local AI Server","openai_compatible","http://127.0.0.1:1234/v1"),
        }
        value=values.get(preset)
        if not value:return
        name,kind,url=value
        self.provider_name.setText(name)
        self.provider_type.setCurrentIndex(max(0,self.provider_type.findData(kind)))
        self.provider_url.setText(url)

    def load_provider_form(self):
        provider_id=self.provider_list.currentData()
        provider=next((item for item in self.local_providers if item["id"]==provider_id),None)
        if not provider:return
        self.provider_name.setText(provider["name"])
        self.provider_type.setCurrentIndex(max(0,self.provider_type.findData(provider["provider_type"])))
        self.provider_url.setText(provider["base_url"])
        self.provider_key.clear()
        self.provider_key.setPlaceholderText(
            "Saved locally — leave blank to keep" if provider.get("has_api_key") else "Optional local token"
        )
        self.provider_feedback.setText(
            "Built-in Ollama provider. You can edit or disable it, but it cannot be removed."
            if provider.get("is_default") else "Edit this local engine connection."
        )

    def refresh_local_providers(self, status=None, selected_id=None):
        online={}
        try:
            if status is None:
                status=call_api("/api/local-ai/status")
            online={item["id"]:item for item in status.get("providers",[])}
        except Exception:
            pass
        self.local_providers=call_api("/api/local-ai/providers")
        self.provider_list.blockSignals(True)
        self.provider_list.clear()
        self.provider_list.addItem("Select local engine","")
        for item in self.local_providers:
            state=online.get(item["id"],{})
            suffix=" · Online" if state.get("connected") else " · Offline" if item["enabled"] else " · Disabled"
            self.provider_list.addItem(item["name"]+suffix,item["id"])
        target=selected_id or ""
        self.provider_list.setCurrentIndex(max(0,self.provider_list.findData(target)))
        self.provider_list.blockSignals(False)
        if target:
            self.load_provider_form()

    def save_local_provider(self):
        provider_id=self.provider_list.currentData()
        payload={
            "name":self.provider_name.text().strip(),
            "provider_type":self.provider_type.currentData(),
            "base_url":self.provider_url.text().strip(),
            "api_key":self.provider_key.text(),
            "enabled":True,
        }
        if not payload["name"]:
            return QMessageBox.warning(self,"LORE Chat","Enter a connection name.")
        try:
            saved=call_api(
                "/api/local-ai/providers/"+provider_id if provider_id else "/api/local-ai/providers",
                "PUT" if provider_id else "POST",
                payload,
            )
            self.provider_feedback.setText("Saved. Testing the local server…")
            self.refresh_local_providers(selected_id=saved["id"])
            self.load_models()
            self.test_local_provider()
        except Exception as error:
            self.provider_feedback.setText(str(error))

    def test_local_provider(self):
        provider_id=self.provider_list.currentData()
        if not provider_id:
            return QMessageBox.warning(self,"LORE Chat","Select or save a local engine first.")
        try:
            result=call_api("/api/local-ai/providers/"+provider_id+"/test","POST")
            if not result.get("success"):
                raise RuntimeError(result.get("error","The local server did not respond."))
            self.provider_feedback.setText("Connected successfully · "+str(result["model_count"])+" model(s) available.")
            self.load_models()
        except Exception as error:
            self.provider_feedback.setText(str(error))

    def delete_local_provider(self):
        provider_id=self.provider_list.currentData()
        provider=next((item for item in self.local_providers if item["id"]==provider_id),None)
        if not provider:return
        if provider.get("is_default"):
            return QMessageBox.warning(self,"LORE Chat","The built-in Ollama provider cannot be removed. You can edit it.")
        if QMessageBox.question(self,"Remove Local Engine","Remove this connection? Model files in the other app will not be deleted.")!=QMessageBox.StandardButton.Yes:
            return
        try:
            call_api("/api/local-ai/providers/"+provider_id,"DELETE")
            self.reset_provider_form()
            self.refresh_local_providers()
            self.load_models()
        except Exception as error:
            self.provider_feedback.setText(str(error))

    def load_plots(self,target=None):
        target=target or self.home_plots
        try:
            target.clear()
            for plot in call_api("/api/plots"):
                item=QListWidgetItem(plot["title"])
                item.setData(Qt.ItemDataRole.UserRole,plot["id"])
                target.addItem(item)
            self.runtime.setText("Local API connected · SQLite ready")
        except Exception as error:
            self.runtime.setText("Backend unavailable")
            QMessageBox.warning(self,"LORE Chat",str(error))

    def _selected_plot_id(self):
        item=self.home_plots.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def create_plot(self):
        data=record_dialog(self,"Create Plot",[("title","Title (1–45)","","text"),("description","Description","","multi"),("prompt","Main Prompt","","multi")])
        if not data:return
        try:
            if not data["title"]:raise RuntimeError("Plot title is required.")
            result=call_api("/api/plots","POST",data)
            self.load_plots()
            self.open_creator(result["id"])
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def edit_home_plot(self):
        plot_id=self._selected_plot_id()
        if plot_id:self.open_creator(plot_id)

    def start_home_story(self):
        plot_id=self._selected_plot_id()
        if plot_id:self.start_story(plot_id)

    def open_creator(self,plot_id):
        try:
            self.plot=call_api("/api/plots/"+plot_id)
            self.overview=call_api("/api/plots/"+plot_id+"/creator-overview")
            self.sections=self.overview.get("sections",{})
            self.creator_title.setText(self.plot["title"])
            self.plot_title.setText(self.plot["title"])
            self.plot_description.setPlainText(self.plot.get("description",""))
            self.plot_prompt.setPlainText(self.plot.get("prompt",""))
            self.refresh_creator()
            self.fill_sections()
            self.show_page("creator")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def refresh_creator(self):
        self.overview=call_api("/api/plots/"+self.plot["id"]+"/creator-overview")
        self.sections=self.overview.get("sections",self.sections)
        for widget,key in [(self.characters,"characters"),(self.profiles,"chat_profiles"),(self.sourcebooks,"sourcebooks"),(self.episodes,"episodes")]:
            widget.clear()
            for row in self.overview.get(key,[]):
                title=row["name"] if key in ("characters","chat_profiles") else row["title"]
                if key=="episodes" and row.get("is_default"):title+=" · DEFAULT"
                item=QListWidgetItem(title);item.setData(Qt.ItemDataRole.UserRole,row["id"]);widget.addItem(item)
        self.fill_sections()

    def fill_sections(self):
        style=self.sections.get("style",{})
        for key,widget in self.style.items():
            value=style.get(key)
            if value is not None:
                if isinstance(widget,QComboBox):widget.setCurrentText(str(value))
                else:widget.setValue(int(value))
        for name,check in self.atmosphere.items():check.setChecked(name in style.get("atmosphere",[]))
        plugins=self.sections.get("plugins",{})
        for key,check in self.plugins.items():check.setChecked(bool(plugins.get(key,False)))
        about=self.sections.get("about",{})
        for key,widget in self.about.items():
            value=about.get(key,"")
            if key=="tags" and isinstance(value,list):value=", ".join(value)
            if isinstance(widget,QLineEdit):widget.setText(str(value))
            else:widget.setPlainText(str(value))
        self.visibility.setCurrentText(about.get("visibility","private"))
        setup=self.sections.get("setup",{})
        for combo in [self.setup_model]:
            combo.clear();combo.addItem("");combo.addItems([x["name"] for x in self.models])
        self.setup_model.setCurrentIndex(max(0,self.setup_model.findData(setup.get("model",""))))
        self.setup_profile.clear();self.setup_profile.addItem("")
        for item in self.overview.get("chat_profiles",[]):self.setup_profile.addItem(item["name"],item["id"])
        self.setup_profile.setCurrentIndex(max(0,self.setup_profile.findData(setup.get("default_chat_profile_id"))))
        self.setup_episode.clear();self.setup_episode.addItem("")
        for item in self.overview.get("episodes",[]):self.setup_episode.addItem(item["title"],item["id"])
        self.setup_episode.setCurrentIndex(max(0,self.setup_episode.findData(setup.get("default_episode_id"))))
        self.setup_context.setCurrentText(str(setup.get("context_length",self.model_config.get("default_context_length",4096))))
        self.setup_date.setText(setup.get("start_date",""));self.setup_time.setText(setup.get("start_time",""))
        self.setup_start.setCurrentText(setup.get("startup_behavior","episode"))

    def save_plot_prompt(self):
        try:
            self.plot=call_api("/api/plots/"+self.plot["id"],"PUT",{
                "title":self.plot_title.text().strip(),"description":self.plot_description.toPlainText(),"prompt":self.plot_prompt.toPlainText()
            })
            self.creator_title.setText(self.plot["title"]);self.load_plots()
            QMessageBox.information(self,"LORE Chat","Prompt saved.")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def _selected(self,widget):
        item=widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def add_character(self):
        if len(self.overview.get("characters",[]))>=10:return QMessageBox.warning(self,"LORE Chat","This Plot already has ten Character Profiles.")
        data=record_dialog(self,"New Character",[("name","Name (25)","","text"),("description","Description","","multi"),("appearance","Appearance","","multi"),("personality","Personality","","multi"),("instructions","Instructions","","multi"),("goals","Goals","","multi")])
        if not data:return
        try:
            character=call_api(f"/api/plots/{self.plot['id']}/characters","POST",{k:data[k] for k in ("name","description","appearance","personality")})
            call_api(f"/api/characters/{character['id']}","PUT",{k:data[k] for k in ("name","description","appearance","personality","instructions")})
            call_api(f"/api/characters/{character['id']}/details","PUT",{"goals":data["goals"]})
            self.refresh_creator()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def edit_character(self):
        char_id=self._selected(self.characters)
        item=next((x for x in self.overview.get("characters",[]) if x["id"]==char_id),None)
        if not item:return QMessageBox.warning(self,"LORE Chat","Select a character.")
        detail=item.get("details",{})
        data=record_dialog(self,"Edit Character",[
            ("name","Name",item["name"],"text"),("description","Description",item.get("description",""),"multi"),
            ("appearance","Appearance",item.get("appearance",""),"multi"),("personality","Personality",item.get("personality",""),"multi"),
            ("speech_pattern","Speech pattern",detail.get("speech_pattern",""),"multi"),
            ("background","Background",detail.get("background",""),"multi"),("goals","Goals",detail.get("goals",""),"multi"),
            ("fears","Fears",detail.get("fears",""),"multi"),("secrets","Secrets",detail.get("secrets",""),"multi"),
            ("instructions","Instructions",item.get("instructions",""),"multi")
        ])
        if not data:return
        try:
            base={k:data[k] for k in ("name","description","appearance","personality","instructions")}
            call_api("/api/characters/"+char_id,"PUT",base)
            call_api("/api/characters/"+char_id+"/details","PUT",{k:v for k,v in data.items() if k not in base})
            self.refresh_creator()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def delete_character(self):
        char_id=self._selected(self.characters)
        if not char_id:return
        if QMessageBox.question(self,"Delete","Delete selected Character Profile?")!=QMessageBox.StandardButton.Yes:return
        try:call_api("/api/characters/"+char_id,"DELETE");self.refresh_creator()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def add_profile(self):
        if len(self.overview.get("chat_profiles",[]))>=5:return QMessageBox.warning(self,"LORE Chat","This Plot already has five Chat Profiles.")
        data=record_dialog(self,"New Player Profile",[("name","Name","","text"),("description","Description","","multi"),("appearance","Appearance","","multi"),("personality","Personality","","multi"),("role","Role","","multi"),("instructions","Instructions","","multi")])
        if data:
            try:call_api(f"/api/plots/{self.plot['id']}/chat-profiles","POST",data);self.refresh_creator()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def edit_profile(self):
        profile_id=self._selected(self.profiles)
        item=next((x for x in self.overview.get("chat_profiles",[]) if x["id"]==profile_id),None)
        if not item:return QMessageBox.warning(self,"LORE Chat","Select a Chat Profile.")
        data=record_dialog(self,"Edit Player Profile",[(k.replace("_"," ").title(),k.replace("_"," ").title(),item.get(k,""),"multi" if k!="name" else "text") for k in ["name","description","appearance","personality","role","instructions"]])
        if data:
            try:call_api("/api/chat-profiles/"+profile_id,"PUT",data);self.refresh_creator()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def delete_profile(self):
        profile_id=self._selected(self.profiles)
        if not profile_id:return
        if QMessageBox.question(self,"Delete","Delete selected player Chat Profile?")!=QMessageBox.StandardButton.Yes:return
        try:call_api("/api/chat-profiles/"+profile_id,"DELETE");self.refresh_creator()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def add_sourcebook(self):
        title,ok=QInputDialog.getText(self,"New Sourcebook","Title:")
        if ok and title.strip():
            try:call_api(f"/api/plots/{self.plot['id']}/sourcebooks","POST",{"title":title.strip(),"description":""});self.refresh_creator()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def load_entries(self,current,previous=None):
        self.entries.clear()
        if not current:return
        try:
            items=call_api(f"/api/plots/{self.plot['id']}/sourcebook-entries")
            self.current_entries=[x for x in items if x["sourcebook_id"]==current.data(Qt.ItemDataRole.UserRole)]
            for entry in self.current_entries:
                item=QListWidgetItem(entry["title"]+" · "+", ".join(json.loads(entry.get("keywords","[]"))))
                item.setData(Qt.ItemDataRole.UserRole,entry["id"]);self.entries.addItem(item)
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def add_entry(self):
        book=self._selected(self.sourcebooks)
        if not book:return QMessageBox.warning(self,"LORE Chat","Select a Sourcebook.")
        data=record_dialog(self,"Sourcebook Entry",[("title","Title","","text"),("keywords","Keywords, comma-separated","","text"),("category","Category","Custom","text"),("priority","Priority","50","number"),("content","Content","","multi")])
        if not data:return
        keywords=[x.strip() for x in data["keywords"].split(",") if x.strip()]
        if len(keywords)>5:return QMessageBox.warning(self,"LORE Chat","Use up to five keywords.")
        try:
            call_api("/api/sourcebooks/"+book+"/entries","POST",{
                "title":data["title"],"keywords":keywords,"category":data["category"],"priority":data["priority"],
                "content":data["content"],"enabled":True,"always_active":False,"case_sensitive":False,"whole_word":False
            })
            self.load_entries(self.sourcebooks.currentItem())
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def delete_entry(self):
        entry=self._selected(self.entries)
        if entry:
            try:call_api("/api/sourcebook-entries/"+entry,"DELETE");self.load_entries(self.sourcebooks.currentItem())
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def save_style(self):
        data={}
        for key,widget in self.style.items():
            data[key]=widget.currentText() if isinstance(widget,QComboBox) else widget.value()
        data["atmosphere"]=[key for key,check in self.atmosphere.items() if check.isChecked()]
        if len(data["atmosphere"])>2:return QMessageBox.warning(self,"LORE Chat","Choose at most two atmospheres.")
        try:call_api(f"/api/plots/{self.plot['id']}/sections/style","PUT",data);QMessageBox.information(self,"LORE Chat","Style saved.")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def save_plugins(self):
        data={key:check.isChecked() for key,check in self.plugins.items()}
        try:call_api(f"/api/plots/{self.plot['id']}/sections/plugins","PUT",data);QMessageBox.information(self,"LORE Chat","Plugins saved.")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def add_episode(self):
        if len(self.overview.get("episodes",[]))>=5:return QMessageBox.warning(self,"LORE Chat","Maximum of five Episodes.")
        data=record_dialog(self,"New Episode",[("title","Title","","text"),("description","Description","","multi"),("opening_scene","Opening Scene (3,300)","","multi")])
        if data:
            try:call_api(f"/api/plots/{self.plot['id']}/episodes","POST",data);self.refresh_creator()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def edit_episode(self):
        episode_id=self._selected(self.episodes)
        item=next((x for x in self.overview.get("episodes",[]) if x["id"]==episode_id),None)
        if not item:return QMessageBox.warning(self,"LORE Chat","Select an Episode.")
        data=record_dialog(self,"Edit Episode",[("title","Title",item["title"],"text"),("description","Description",item.get("description",""),"multi"),("opening_scene","Opening Scene",item.get("opening_scene",""),"multi")])
        if data:
            data["is_default"]=bool(item.get("is_default"))
            try:call_api("/api/episodes/"+episode_id,"PUT",data);self.refresh_creator()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def delete_episode(self):
        episode_id=self._selected(self.episodes)
        if episode_id:
            try:call_api("/api/episodes/"+episode_id,"DELETE");self.refresh_creator()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def set_default_episode(self):
        episode_id=self._selected(self.episodes)
        item=next((x for x in self.overview.get("episodes",[]) if x["id"]==episode_id),None)
        if not item:return QMessageBox.warning(self,"LORE Chat","Select an Episode.")
        try:call_api("/api/episodes/"+episode_id,"PUT",{"title":item["title"],"description":item.get("description",""),"opening_scene":item.get("opening_scene",""),"is_default":True});self.refresh_creator()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def save_about(self):
        data={}
        for key,widget in self.about.items():
            value=widget.text() if isinstance(widget,QLineEdit) else widget.toPlainText()
            if key=="tags":value=[x.strip() for x in value.split(",") if x.strip()]
            data[key]=value
        data["visibility"]=self.visibility.currentText()
        try:call_api(f"/api/plots/{self.plot['id']}/sections/about","PUT",data);QMessageBox.information(self,"LORE Chat","About saved.")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def save_setup(self):
        data={"model":self.setup_model.currentData() or "","default_chat_profile_id":self.setup_profile.currentData(),
              "default_episode_id":self.setup_episode.currentData(),"context_length":int(self.setup_context.currentText()),
              "start_date":self.setup_date.text(),"start_time":self.setup_time.text(),"startup_behavior":self.setup_start.currentText()}
        try:call_api(f"/api/plots/{self.plot['id']}/sections/setup","PUT",data);QMessageBox.information(self,"LORE Chat","Setup saved.")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def start_creator_story(self):
        if self.plot:self.start_story(self.plot["id"])

    def start_story(self,plot_id):
        try:
            plot=call_api("/api/plots/"+plot_id)
            overview=call_api("/api/plots/"+plot_id+"/creator-overview")
            setup=overview.get("sections",{}).get("setup",{})
            default_episode=next((x["id"] for x in overview["episodes"] if x.get("is_default")),None)
            episode=None if setup.get("startup_behavior")=="blank" else (setup.get("default_episode_id") or default_episode)
            profile=setup.get("default_chat_profile_id") or (overview["chat_profiles"][0]["id"] if overview["chat_profiles"] else None)
            chat=call_api("/api/chats","POST",{"episode_id":episode,"chat_profile_id":profile,"title":plot["title"],
                "model":setup.get("model") or self.model_config.get("primary_model","")},params={"plot_id":plot_id})
            self.open_chat(chat["id"])
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def open_chat(self,chat_id):
        try:
            items=call_api("/api/chats",params={"include_archived":True})
            self.chat=next((x for x in items if x["id"]==chat_id),None)
            if not self.chat:raise RuntimeError("Conversation not found.")
            self.chat_title.setText(self.chat["title"])
            self._fill_model_combo(self.chat_model,self.chat.get("model") or self.model_config.get("primary_model",""))
            self.load_messages();self.show_page("chat")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def load_messages(self, exclude_latest_assistant=False):
        if not self.chat:return
        items=call_api("/api/chats/"+self.chat["id"]+"/messages")
        if exclude_latest_assistant and items and items[-1]["role"] == "assistant":
            items = items[:-1]
        self.chat_log.setPlainText("\n\n".join(f"[{x['role'].upper()}]\n{x['content']}" for x in items))
        self.chat_log.moveCursor(QTextCursor.MoveOperation.End)
        latest = next((item["content"] for item in reversed(items) if item["role"] == "assistant"), "")
        self.refresh_chat_roster(latest)

    def refresh_chat_roster(self, latest_assistant=""):
        self.chat_roster.clear()
        if not self.chat:
            return
        try:
            overview=call_api("/api/plots/"+self.chat["plot_id"]+"/creator-overview")
            active=set()
            for line in latest_assistant.splitlines():
                line=line.strip()
                if line.startswith("@") and ":" in line:
                    name=line[1:line.index(":")].strip()
                    if name:
                        active.add(name.casefold())
            for character in overview.get("characters",[]):
                name=character.get("name","Unnamed")
                details=character.get("details",{})
                status=" · SPEAKING" if name.casefold() in active else ""
                item=QListWidgetItem(name+status)
                profile_parts=[
                    character.get("description",""),
                    "Appearance: "+character.get("appearance","") if character.get("appearance") else "",
                    "Personality: "+character.get("personality","") if character.get("personality") else "",
                    "Background: "+details.get("background",details.get("backstory","")) if details.get("background") or details.get("backstory") else "",
                    "Speech pattern: "+details.get("speech_pattern","") if details.get("speech_pattern") else "",
                ]
                item.setToolTip("\n\n".join(value for value in profile_parts if value) or "No additional profile details.")
                if status:
                    item.setForeground(Qt.GlobalColor.cyan)
                self.chat_roster.addItem(item)
            if not overview.get("characters"):
                self.chat_roster.addItem("No Character Profiles in this Plot")
        except Exception as error:
            self.chat_roster.addItem("Profile list unavailable")
            self.chat_roster.setToolTip(str(error))

    def send_message(self):
        if not self.chat:return QMessageBox.warning(self,"LORE Chat","Open a conversation first.")
        text=self.chat_input.toPlainText().strip();model=self.chat_model.currentData()
        if not text:return
        if not model:return QMessageBox.warning(self,"LORE Chat","Select a local model.")
        self.chat_input.clear()
        self.chat_log.appendPlainText(f"\n\n[USER]\n{text}\n\n[LORE]\n")
        end_cursor = self.chat_log.textCursor()
        end_cursor.movePosition(QTextCursor.MoveOperation.End)
        self.stream_start_position = end_cursor.position()
        self._start_stream(text,model,False)

    def _start_stream(self,text,model,regenerate):
        if self.stream and self.stream.isRunning():return
        self.stream=StreamWorker(self.chat["id"],model,text,regenerate)
        self.stream.token.connect(self.append_token);self.stream.reset.connect(self.clear_stream_draft);self.stream.complete.connect(self.stream_complete);self.stream.failed.connect(self.stream_failed)
        self.stream.start();self.send_button.setEnabled(False);self.stop_button.setEnabled(True);self.chat_status.setText("Generating locally…")

    def append_token(self,token):
        cursor=self.chat_log.textCursor();cursor.movePosition(QTextCursor.MoveOperation.End);cursor.insertText(token)
        self.chat_log.setTextCursor(cursor);self.chat_log.ensureCursorVisible()

    def clear_stream_draft(self):
        cursor = self.chat_log.textCursor()
        cursor.setPosition(self.stream_start_position)
        cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.chat_log.setTextCursor(cursor)

    def stream_complete(self,text):
        self.send_button.setEnabled(True);self.stop_button.setEnabled(False)
        self.chat_status.setText("Saved locally." if text else "Generation stopped.")
        self.load_messages()

    def stream_failed(self,error):
        self.send_button.setEnabled(True);self.stop_button.setEnabled(False)
        self.chat_status.setText("Generation failed.")
        QMessageBox.warning(self,"LORE Chat",error)

    def regenerate(self):
        if not self.chat:return
        model=self.chat_model.currentData() or self.chat.get("model","")
        if not model:return QMessageBox.warning(self,"LORE Chat","Choose a model first.")
        self.load_messages(exclude_latest_assistant=True)
        self.chat_log.appendPlainText("\n\n[LORE]\n")
        end_cursor = self.chat_log.textCursor()
        end_cursor.movePosition(QTextCursor.MoveOperation.End)
        self.stream_start_position = end_cursor.position()
        self._start_stream(None,model,True)

    def stop_generation(self):
        if self.stream and self.stream.isRunning():self.stream.stop();self.chat_status.setText("Stopping after the current packet…")

    def export_chat(self):
        if not self.chat:return
        path,_=QFileDialog.getSaveFileName(self,"Export Chat",self.chat["title"]+".md","Markdown (*.md);;Text (*.txt);;JSON (*.json)")
        if not path:return
        fmt="json" if path.endswith(".json") else "txt" if path.endswith(".txt") else "markdown"
        try:
            response=httpx.get(API+"/api/chats/"+self.chat["id"]+"/export",params={"format":fmt},timeout=20)
            response.raise_for_status();Path(path).write_bytes(response.content)
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def memory_dashboard(self):
        if not self.chat:return
        try:
            rows=call_api("/api/chats/"+self.chat["id"]+"/memories")
            dialog=QDialog(self);dialog.setWindowTitle("Story Memory");dialog.resize(600,400)
            layout=QVBoxLayout(dialog);view=QPlainTextEdit();view.setReadOnly(True)
            view.setPlainText("\n\n".join(f"[{x['memory_type']}] {x['content']}" for x in rows) or "No saved memories.")
            layout.addWidget(view)
            add=QPushButton("Add Memory")
            def create():
                data=record_dialog(dialog,"Add Memory",[("content","Story fact","","multi"),("memory_type","Memory type","story_fact","text")])
                if data:
                    call_api("/api/chats/"+self.chat["id"]+"/memories","POST",{**data,"priority":75,"confidence":1,"verified":True})
                    dialog.accept()
            add.clicked.connect(create);layout.addWidget(add);dialog.exec()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def load_chats(self):
        try:
            self.chat_list.clear()
            for chat in call_api("/api/chats",params={"include_archived":self.show_archived_chats}):
                suffix = " · ARCHIVED" if chat.get("archived") else ""
                item=QListWidgetItem(chat["title"]+" · "+chat["plot_title"]+suffix)
                item.setData(Qt.ItemDataRole.UserRole,chat["id"]);self.chat_list.addItem(item)
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def selected_chat(self):
        item=self.chat_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def open_selected_chat(self):
        chat_id=self.selected_chat()
        if chat_id:self.open_chat(chat_id)

    def rename_chat(self):
        chat_id=self.selected_chat()
        if not chat_id:return
        title,ok=QInputDialog.getText(self,"Rename Chat","Conversation title:")
        if ok and title.strip():
            try:call_api("/api/chats/"+chat_id,"PATCH",{"title":title.strip()});self.load_chats()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def toggle_archived_chats(self):
        self.show_archived_chats = not self.show_archived_chats
        self.archive_toggle.setText("Show active" if self.show_archived_chats else "Show archived")
        self.archive_button.setText("Restore" if self.show_archived_chats else "Archive")
        self.load_chats()

    def archive_chat(self):
        chat_id=self.selected_chat()
        if chat_id:
            try:
                all_chats=call_api("/api/chats",params={"include_archived":True})
                selected=next((item for item in all_chats if item["id"]==chat_id),None)
                if selected is None:raise RuntimeError("Conversation not found.")
                call_api("/api/chats/"+chat_id,"PATCH",{"archived":not bool(selected.get("archived",False))})
                self.load_chats()
            except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def delete_chat(self):
        chat_id=self.selected_chat()
        if not chat_id:return
        if QMessageBox.question(self,"Delete","Permanently delete this conversation?")!=QMessageBox.StandardButton.Yes:return
        try:call_api("/api/chats/"+chat_id,"DELETE");self.load_chats()
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def _fill_model_combo(self, combo, selected=""):
        combo.clear()
        combo.addItem("Select local model", "")
        for model in self.models:
            combo.addItem(model.get("label") or model["name"], model["name"])
        match = next(
            (item for item in self.models if item["name"] == selected or item.get("model_id") == selected),
            None,
        )
        combo.setCurrentIndex(max(0, combo.findData(match["name"] if match else "")))

    def load_models(self):
        try:
            selected_provider=self.provider_list.currentData()
            status=call_api("/api/local-ai/status")
            self.models=status.get("models",[])
            self.model_config=call_api("/api/models/config")
            self._fill_model_combo(self.primary_model,self.model_config.get("primary_model",""))
            self._fill_model_combo(self.utility_model,self.model_config.get("utility_model",""))
            self._fill_model_combo(self.setup_model,self.model_config.get("primary_model",""))
            self.context_setting.setCurrentText(str(self.model_config.get("default_context_length",4096)))
            connected=sum(1 for item in status.get("providers",[]) if item.get("connected"))
            total=len(status.get("providers",[]))
            self.ollama_status.setText(
                "Local AI engines online: "+str(connected)+" / "+str(total)+" · "+str(len(self.models))+" model(s)"
                if connected else "No local AI engine is responding. Start Ollama, LM Studio, Jan or another configured server."
            )
            self.runtime.setText("Local API connected · "+str(connected)+" local engine(s) online")
            self.refresh_local_providers(status, selected_provider)
            self.refresh_admin_status()
            if self.chat is not None:
                self._fill_model_combo(self.chat_model,self.chat.get("model") or self.model_config.get("primary_model",""))
        except Exception as error:
            self.ollama_status.setText(str(error))
            self.runtime.setText("Local AI status unavailable")

    def save_model_settings(self):
        try:
            self.model_config=call_api("/api/models/config","PUT",{
                "primary_model":self.primary_model.currentData() or "","utility_model":self.utility_model.currentData() or "",
                "default_context_length":int(self.context_setting.currentText())
            })
            self.load_models();QMessageBox.information(self,"LORE Chat","Model slots saved.")
        except Exception as error:QMessageBox.warning(self,"LORE Chat",str(error))

    def browse_model(self):
        path,_=QFileDialog.getOpenFileName(self,"Select existing GGUF","","GGUF (*.gguf *.ggml)")
        if path:self.model_path.setText(path)

    def import_model(self):
        if self.importer and self.importer.isRunning():return
        path=self.model_path.text().strip();tag=self.model_tag.text().strip()
        if not path or not tag:return QMessageBox.warning(self,"LORE Chat","Select a GGUF file and enter a model tag.")
        self.import_progress.show();self.importer=ImportWorker(path,tag)
        self.importer.complete.connect(self.import_complete);self.importer.failed.connect(self.import_failed)
        self.importer.start()

    def import_complete(self,tag):
        self.import_progress.hide();QMessageBox.information(self,"LORE Chat","Imported model: "+tag);self.load_models()

    def import_failed(self,error):
        self.import_progress.hide();QMessageBox.warning(self,"LORE Chat",error)


def main():
    app=QApplication(sys.argv)
    app.setApplicationName("LORE Chat")
    window=LoreWindow()
    window.show()
    return app.exec()


if __name__=="__main__":
    raise SystemExit(main())
