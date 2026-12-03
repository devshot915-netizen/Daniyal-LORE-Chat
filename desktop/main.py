 from __future__ import annotations

import sys

import httpx
from PySide6.QtWidgets import QApplication, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QTextEdit, QVBoxLayout, QWidget, QListWidget

API_URL = "http://127.0.0.1:8000"


class LoreWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("LORE Chat")
        self.resize(1100, 720)
        self.setMinimumSize(820, 560)
        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(18)

        sidebar = QVBoxLayout()
        brand = QLabel("LORE  CHAT")
        brand.setObjectName("brand")
        sidebar.addWidget(brand)
        sidebar.addWidget(QLabel("YOUR WORLDS"))
        self.plot_list = QListWidget()
        sidebar.addWidget(self.plot_list, 1)
        layout.addLayout(sidebar, 1)

        content = QVBoxLayout()
        heading = QLabel("Your stories, in one place.")
        heading.setObjectName("heading")
        content.addWidget(heading)
        intro = QLabel("Create a Plot. Characters, Sourcebooks and Episodes build on the same local project.")
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        content.addWidget(intro)

        form = QFormLayout()
        self.title_input = QLineEdit()
        self.title_input.setMaxLength(45)
        self.description_input = QTextEdit()
        self.description_input.setMaximumHeight(90)
        self.prompt_input = QTextEdit()
        self.prompt_input.setPlaceholderText("World rules, story premise, narrator and roleplay boundaries…")
        self.prompt_input.setMaximumHeight(180)
        form.addRow("Plot title", self.title_input)
        form.addRow("Description", self.description_input)
        form.addRow("Main Prompt", self.prompt_input)
        content.addLayout(form)

        actions = QHBoxLayout()
        save_button = QPushButton("Save Plot")
        save_button.setObjectName("primary")
        save_button.clicked.connect(self.create_plot)
        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self.load_plots)
        actions.addWidget(save_button)
        actions.addWidget(refresh_button)
        actions.addStretch()
        content.addLayout(actions)
        self.status = QLabel("Local API: checking…")
        self.status.setObjectName("muted")
        content.addWidget(self.status)
        content.addStretch()
        layout.addLayout(content, 3)

        self.setCentralWidget(root)
        self.setStyleSheet("""
            QWidget { background: #111016; color: #eeeaf5; font-family: Segoe UI; font-size: 13px; }
            QLineEdit, QTextEdit, QListWidget { background: #1c1923; border: 1px solid #393342; border-radius: 8px; padding: 9px; }
            QLabel#brand { color: #b69aff; font-size: 20px; font-weight: 800; letter-spacing: 3px; padding: 8px; }
            QLabel#heading { font-size: 26px; font-weight: 700; }
            QLabel#muted { color: #a49cac; }
            QPushButton { background: #2a2534; border: 1px solid #473c5c; border-radius: 8px; padding: 10px 16px; }
            QPushButton#primary { background: #8565d4; border: 0; font-weight: 700; }
            QPushButton:hover { border-color: #ab91ea; }
        """)
        self.load_plots()

    def load_plots(self) -> None:
        try:
            response = httpx.get(API_URL + "/api/plots", timeout=2)
            response.raise_for_status()
            self.plot_list.clear()
            for plot in response.json():
                self.plot_list.addItem(plot["title"])
            self.status.setText("Connected to the shared local LORE database.")
        except httpx.HTTPError:
            self.status.setText("Local API is not running. Start the backend with start_web.bat first.")

    def create_plot(self) -> None:
        title = self.title_input.text().strip()
        if not title:
            QMessageBox.warning(self, "LORE Chat", "Enter a Plot title first.")
            return
        try:
            response = httpx.post(API_URL + "/api/plots", json={
                "title": title,
                "description": self.description_input.toPlainText(),
                "prompt": self.prompt_input.toPlainText(),
            }, timeout=5)
            response.raise_for_status()
            self.title_input.clear()
            self.description_input.clear()
            self.prompt_input.clear()
            self.load_plots()
            QMessageBox.information(self, "LORE Chat", "Plot saved to the shared local database.")
        except httpx.HTTPError as error:
            QMessageBox.critical(self, "LORE Chat", "Could not save Plot: " + str(error))


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("LORE Chat")
    window = LoreWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
