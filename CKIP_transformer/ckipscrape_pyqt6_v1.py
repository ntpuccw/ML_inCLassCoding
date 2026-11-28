'''

CKIP 網頁爬蟲之 PyQt6 GUI 實作：建立使用者介面，使用者可輸入文字，按下送出後，
程式會啟動 Selenium 爬蟲，將文字送至〈中研院中文錯字偵錯〉系統網頁，
並抓取校正結果顯示於介面上。

'''


import sys
import time

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class CkipWorker(QObject):
    status_changed = pyqtSignal(str)
    result_ready = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, input_text: str):
        super().__init__()
        self.input_text = input_text

    def run(self):
        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)

        driver = webdriver.Chrome(options=options)
        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
        )

        try:
            self.status_changed.emit("正在連線到 CKIP 服務...")
            driver.get("https://ckip.iis.sinica.edu.tw/service/typo/")
            time.sleep(2)

            self.status_changed.emit("輸入文字中...")
            input_box = driver.find_element(By.CSS_SELECTOR, "#input_area")
            input_box.clear()
            input_box.send_keys(self.input_text)

            driver.execute_script(
                "var el = document.getElementById('output_area'); if(el) el.innerHTML = '';"
            )

            button = driver.find_element(By.CSS_SELECTOR, "input[type='button']")
            button.click()

            self.status_changed.emit("等待校正結果...")
            wait = WebDriverWait(driver, 20)
            wait.until(
                lambda d: d.find_element(By.ID, "output_area").text.strip() != ""
            )

            output_area = driver.find_element(By.ID, "output_area")
            result = output_area.text
            self.result_ready.emit(result)
            self.status_changed.emit("完成")

        except Exception as exc:
            self.result_ready.emit(f"[錯誤] {exc}")
            self.status_changed.emit("發生錯誤")
        finally:
            driver.quit()
            self.finished.emit()


class CkipWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CKIP 錯字校正工具 (PyQt6)")
        self.resize(430, 320)

        self.worker_thread = None
        self.worker = None

        self._build_ui()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        input_label = QLabel("請輸入要校正的文字：")
        layout.addWidget(input_label)

        self.input_box = QTextEdit()
        self.input_box.setPlainText("最進有點忙，晚上在來寫程式。")
        self.input_box.setMinimumHeight(120)
        layout.addWidget(self.input_box)

        self.submit_button = QPushButton("送出校正")
        self.submit_button.clicked.connect(self.on_submit)
        layout.addWidget(self.submit_button)

        self.status_label = QLabel("就緒")
        layout.addWidget(self.status_label)

        result_label = QLabel("校正結果：")
        layout.addWidget(result_label)

        self.result_box = QTextEdit()
        self.result_box.setReadOnly(True)
        layout.addWidget(self.result_box)

    def on_submit(self):
        text = self.input_box.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "提示", "請先輸入文字")
            return

        self.submit_button.setEnabled(False)
        self.result_box.clear()
        self.status_label.setText("準備中...")

        self.worker_thread = QThread(self)
        self.worker = CkipWorker(text)
        self.worker.moveToThread(self.worker_thread)

        self.worker_thread.started.connect(self.worker.run)
        self.worker.status_changed.connect(self.status_label.setText)
        self.worker.result_ready.connect(self.result_box.setPlainText)
        self.worker.finished.connect(self.on_worker_finished)

        self.worker.finished.connect(self.worker_thread.quit)
        self.worker_thread.finished.connect(self.worker.deleteLater)
        self.worker_thread.finished.connect(self.worker_thread.deleteLater)

        self.worker_thread.start()

    def on_worker_finished(self):
        self.submit_button.setEnabled(True)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = CkipWindow()
    win.show()
    sys.exit(app.exec())
