'''

CKIP 網頁爬蟲之 PyQt6 GUI 實作：建立使用者介面，使用者可輸入文字，按下送出後，
程式會啟動 Selenium 爬蟲，將文字送至〈中研院中文錯字偵錯〉系統網頁，
並抓取校正結果顯示於介面上。

v2 版利用 ckip_transformer 加入延伸服務，改進了對中文 "再", "在", "的", 
"得", "地"等詞彙的處理，並在校正結果中提供點擊字詞查詢相關辭典的功能。

'''
import sys
import html
import re
import time
from urllib.parse import quote, unquote

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ckip_transformer import RuleBasedChecker
from search_dict import search_dictionary


_CORRECTION_PATTERN = re.compile(r"\{([^{}>]+?)>([^{}>]+?)\}")


def normalize_ckip_result(text: str) -> str:
    return _CORRECTION_PATTERN.sub(r"\2", text)


def _is_chinese_char(char: str) -> bool:
    return "\u4e00" <= char <= "\u9fff"


def build_clickable_result_html(text: str) -> str:
    segments = []

    def append_plain(fragment: str) -> None:
        if not fragment:
            return
        if segments and not segments[-1]["clickable"]:
            segments[-1]["text"] += fragment
        else:
            segments.append({"text": fragment, "clickable": False})

    def append_clickable(fragment: str) -> None:
        if not fragment:
            return
        segments.append({"text": fragment, "clickable": True})

    cursor = 0
    for match in _CORRECTION_PATTERN.finditer(text):
        append_plain(text[cursor:match.start()])

        corrected_word = match.group(2)
        if (
            len(corrected_word) == 1
            and segments
            and not segments[-1]["clickable"]
            and segments[-1]["text"]
            and _is_chinese_char(segments[-1]["text"][-1])
        ):
            previous_text = segments[-1]["text"]
            corrected_word = previous_text[-1] + corrected_word
            segments[-1]["text"] = previous_text[:-1]
            if not segments[-1]["text"]:
                segments.pop()

        append_clickable(corrected_word)
        cursor = match.end()

    append_plain(text[cursor:])

    html_parts = []
    for segment in segments:
        escaped_text = html.escape(segment["text"]).replace("\n", "<br/>")
        if segment["clickable"]:
            fragment = html.escape(segment["text"], quote=True)
            html_parts.append(f'<a href="#{fragment}">{escaped_text}</a>')
        else:
            html_parts.append(escaped_text)

    return '<div style="white-space: pre-wrap; line-height: 1.6;">' + "".join(html_parts) + "</div>"


def build_tokenized_result_html(text: str) -> str:
    html_parts = []
    token_pattern = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9_]+|\s+|.")

    for match in token_pattern.finditer(text):
        token = match.group(0)
        if not token:
            continue
        if token.isspace():
            html_parts.append(html.escape(token).replace("\n", "<br/>") )
            continue

        escaped_text = html.escape(token).replace("\n", "<br/>")
        if re.fullmatch(r"[\u4e00-\u9fff]+|[A-Za-z0-9_]+", token):
            fragment = html.escape(token, quote=True)
            html_parts.append(f'<a href="#{fragment}">{escaped_text}</a>')
        else:
            html_parts.append(escaped_text)

    return '<div style="white-space: pre-wrap; line-height: 1.6;">' + "".join(html_parts) + "</div>"


def build_display_result_html(text: str) -> str:
    if _CORRECTION_PATTERN.search(text):
        return build_clickable_result_html(text)
    return build_tokenized_result_html(text)


def extract_web_corrected_words(text: str) -> list[str]:
    corrected_words = []
    cursor = 0

    for match in _CORRECTION_PATTERN.finditer(text):
        plain_fragment = text[cursor:match.start()]
        corrected_word = match.group(2)

        if (
            len(corrected_word) == 1
            and plain_fragment
            and _is_chinese_char(plain_fragment[-1])
        ):
            corrected_word = plain_fragment[-1] + corrected_word

        corrected_words.append(corrected_word)
        cursor = match.end()

    return corrected_words


def build_corrected_sentence_html(
    raw_text: str,
    corrected_sentence: str,
    checker: RuleBasedChecker,
    applied_suggestions,
) -> str:
    web_corrected_words = extract_web_corrected_words(raw_text)
    tagged_tokens = checker.sorter.tag_sentences([corrected_sentence])[0]
    suggestion_map = {suggestion.index: suggestion for suggestion in applied_suggestions}

    html_parts = []
    web_index = 0

    for index, token in enumerate(tagged_tokens):
        escaped_text = html.escape(token.word).replace("\n", "<br/>")

        if index in suggestion_map:
            suggestion = suggestion_map[index]
            payload = quote(
                "\n".join(
                    [
                        suggestion.original,
                        suggestion.suggested,
                        f"{suggestion.confidence:.2f}",
                        suggestion.reason,
                        suggestion.context,
                    ]
                ),
                safe="",
            )
            html_parts.append(f'<a href="#reason|{payload}">{escaped_text}</a>')
        elif web_index < len(web_corrected_words) and token.word == web_corrected_words[web_index]:
            fragment = html.escape(token.word, quote=True)
            html_parts.append(f'<a href="#dict|{fragment}">{escaped_text}</a>')
            web_index += 1
        else:
            html_parts.append(escaped_text)

    return '<div style="white-space: pre-wrap; line-height: 1.6;">' + "".join(html_parts) + "</div>"


def extract_related_keyword(text: str) -> str:
    match = _CORRECTION_PATTERN.search(text)
    if match:
        prefix_chars = re.findall(r"[\u4e00-\u9fff]", text[: match.start()])
        if prefix_chars:
            return prefix_chars[-1] + match.group(2)
        return match.group(2)

    normalized_text = normalize_ckip_result(text).strip()
    chinese_chunks = re.findall(r"[\u4e00-\u9fff]{2,}", normalized_text)
    if chinese_chunks:
        return chinese_chunks[0][:2]
    return ""


class CkipWorker(QObject):
    raw_result_ready = pyqtSignal(str)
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
        checker = RuleBasedChecker()
        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
        )

        try:
            self.status_changed.emit("正在連線到 CKIP 服務...")
            driver.get("https://ckip.iis.sinica.edu.tw/service/typo/")
            
            # Check if page shows maintenance message
            page_source = driver.page_source
            if "維護" in page_source or "maintenance" in page_source.lower():
                raise Exception("CKIP 服務目前維護中，請稍後再試")
            
            # Wait for the input element to be available
            self.status_changed.emit("等待頁面載入...")
            wait = WebDriverWait(driver, 20)
            try:
                input_box = wait.until(
                    lambda d: d.find_element(By.CSS_SELECTOR, "#input_area")
                )
            except:
                # Try alternative selectors if the primary one fails
                try:
                    input_box = wait.until(
                        lambda d: d.find_element(By.CSS_SELECTOR, "textarea")
                    )
                except:
                    input_box = wait.until(
                        lambda d: d.find_element(By.CSS_SELECTOR, "input[type='text']")
                    )

            self.status_changed.emit("輸入文字中...")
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
            raw_result = output_area.text
            self.raw_result_ready.emit(raw_result)

            normalized_result = normalize_ckip_result(raw_result)
            corrected_result, applied_suggestions, _ = checker.corrected_candidate(
                normalized_result,
                confidence_threshold=0.80,
            )
            if applied_suggestions:
                normalized_result = corrected_result

            display_html = build_corrected_sentence_html(
                raw_result,
                normalized_result,
                checker,
                applied_suggestions,
            )
            self.result_ready.emit(display_html)
            self.status_changed.emit("完成")

        except Exception as exc:
            error_text = f"[錯誤] {exc}"
            self.raw_result_ready.emit(error_text)
            self.result_ready.emit(error_text)
            self.status_changed.emit("發生錯誤")
            import traceback
            print(f"Full traceback:\n{traceback.format_exc()}")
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
        self.dict_thread = None
        self.dict_worker = None

        self.status_label = QLabel("就緒")
        self.statusBar().addWidget(self.status_label, 1)

        self._build_ui()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        label_font = QFont()
        label_font.setPointSize(12)
        
        content_font = QFont()
        content_font.setPointSize(14)
        
        button_font = QFont()
        button_font.setPointSize(12)
        button_font.setBold(True)

        input_label = QLabel("請輸入要校正的文字：")
        input_label.setFont(label_font)
        layout.addWidget(input_label)

        self.input_box = QTextEdit()
        self.input_box.setPlainText("最進有點忙，晚上在來寫程式。")
        self.input_box.setMinimumHeight(120)
        self.input_box.setFont(content_font)
        layout.addWidget(self.input_box)

        self.submit_button = QPushButton("送出校正")
        self.submit_button.setFont(button_font)
        self.submit_button.setStyleSheet("background-color: gray; color: white;")
        self.submit_button.clicked.connect(self.on_submit)
        layout.addWidget(self.submit_button)

        result_label = QLabel("校正字詞：")
        result_label.setFont(label_font)
        layout.addWidget(result_label)

        self.result_box = QTextEdit()
        self.result_box.setReadOnly(True)
        self.result_box.setFont(content_font)
        layout.addWidget(self.result_box)

        corrected_label = QLabel("校正結果：")
        corrected_label.setFont(label_font)
        layout.addWidget(corrected_label)

        self.corrected_box = QTextBrowser()
        self.corrected_box.setOpenExternalLinks(False)
        self.corrected_box.setFont(content_font)
        self.corrected_box.anchorClicked.connect(self.on_corrected_word_clicked)
        layout.addWidget(self.corrected_box)

        related_label = QLabel("結果分析：")
        related_label.setFont(label_font)
        layout.addWidget(related_label)

        self.related_dict_box = QTextEdit()
        self.related_dict_box.setReadOnly(True)
        self.related_dict_box.setFont(content_font)
        layout.addWidget(self.related_dict_box)

    def on_submit(self):
        text = self.input_box.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "提示", "請先輸入文字")
            return

        self.submit_button.setEnabled(False)
        self.result_box.clear()
        self.corrected_box.clear()
        self.related_dict_box.clear()
        self.status_label.setText("準備中...")

        self.worker_thread = QThread(self)
        self.worker = CkipWorker(text)
        self.worker.moveToThread(self.worker_thread)

        self.worker_thread.started.connect(self.worker.run)
        self.worker.raw_result_ready.connect(self.result_box.setPlainText)
        self.worker.status_changed.connect(self.status_label.setText)
        self.worker.result_ready.connect(self._handle_result_ready)
        self.worker.finished.connect(self.on_worker_finished)

        self.worker.finished.connect(self.worker_thread.quit)
        self.worker_thread.finished.connect(self.worker.deleteLater)
        self.worker_thread.finished.connect(self.worker_thread.deleteLater)

        self.worker_thread.start()

    def on_worker_finished(self):
        self.submit_button.setEnabled(True)

    def _handle_result_ready(self, text: str):
        if text.startswith("[錯誤]"):
            self.corrected_box.setPlainText(text)
        else:
            self.corrected_box.setHtml(text)
        self.related_dict_box.clear()

    def on_corrected_word_clicked(self, url):
        fragment = url.fragment().strip()
        if not fragment:
            return

        if fragment.startswith("reason|"):
            payload = fragment.split("|", 1)[1]
            lines = unquote(payload).split("\n")
            if len(lines) < 5:
                return

            original, suggested, confidence, reason, context = lines[:5]
            self.related_dict_box.setPlainText(
                f"校正建議：{original} -> {suggested}\n"
                f"信心：{confidence}\n"
                f"理由：{reason}\n"
                f"上下文：{context}"
            )
            self.status_label.setText(f"顯示校正說明：{original} -> {suggested}")
            return

        if fragment.startswith("dict|"):
            word = fragment.split("|", 1)[1].strip()
        else:
            word = fragment

        self.related_dict_box.clear()
        self.status_label.setText(f"查詢相關辭典：{word}...")

        self.dict_thread = QThread(self)
        self.dict_worker = DictionaryWorker(word)
        self.dict_worker.moveToThread(self.dict_thread)

        self.dict_thread.started.connect(self.dict_worker.run)
        self.dict_worker.status_changed.connect(self.status_label.setText)
        self.dict_worker.result_ready.connect(self.related_dict_box.setPlainText)
        self.dict_worker.finished.connect(self.dict_thread.quit)
        self.dict_worker.finished.connect(self.dict_worker.deleteLater)
        self.dict_thread.finished.connect(self.dict_thread.deleteLater)

        self.dict_thread.start()


class DictionaryWorker(QObject):
    status_changed = pyqtSignal(str)
    result_ready = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, keyword: str):
        super().__init__()
        self.keyword = keyword

    def run(self):
        try:
            result = search_dictionary(self.keyword)
            self.result_ready.emit(result)
            self.status_changed.emit("完成")
        except Exception as exc:
            self.result_ready.emit(f"[錯誤] {exc}")
            self.status_changed.emit("發生錯誤")
        finally:
            self.finished.emit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = CkipWindow()
    win.show()
    sys.exit(app.exec())
