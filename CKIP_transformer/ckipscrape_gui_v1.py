'''
CKIP 網頁爬蟲之 tkinter GUI 實作：建立使用者介面，使用者可輸入文字，按下送出後，
程式會啟動 Selenium 爬蟲，將文字送至〈中研院中文錯字偵錯〉系統網頁，
並抓取校正結果顯示於介面上。
'''
import tkinter as tk
from tkinter import ttk, scrolledtext
import threading

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import time


def run_ckip(input_text: str, result_callback, status_callback):
    """Run CKIP typo correction in headless Chrome and return result via callback."""
    options = Options()
    options.add_argument("--headless=new")          # modern headless mode
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    # Reduce bot-detection fingerprint
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=options)
    # Hide the webdriver property from JS detection
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
    )
    try:
        status_callback("正在連線到 CKIP 服務...")
        driver.get("https://ckip.iis.sinica.edu.tw/service/typo/")
        time.sleep(2)

        status_callback("輸入文字中...")
        input_box = driver.find_element(By.CSS_SELECTOR, "#input_area")
        input_box.clear()
        input_box.send_keys(input_text)

        # Clear any previous output before submitting
        driver.execute_script(
            "var el = document.getElementById('output_area'); if(el) el.innerHTML = '';"
        )

        button = driver.find_element(By.CSS_SELECTOR, "input[type='button']")
        button.click()

        status_callback("等待校正結果...")
        # output_area is a <div>; wait until its .text is non-empty
        wait = WebDriverWait(driver, 20)
        wait.until(
            lambda d: d.find_element(By.ID, "output_area").text.strip() != ""
        )

        output_area = driver.find_element(By.ID, "output_area")
        result = output_area.text
        result_callback(result)
        status_callback("完成")
    except Exception as exc:
        result_callback(f"[錯誤] {exc}")
        status_callback("發生錯誤")
    finally:
        driver.quit()


class CKIPApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CKIP 錯字校正工具")
        self.resizable(True, True)
        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}

        # ── Input section ──────────────────────────────────────────────
        tk.Label(self, text="請輸入要校正的文字：", anchor="w").pack(fill="x", **pad)

        self.input_box = scrolledtext.ScrolledText(
            self, height=5, wrap=tk.WORD, font=("Arial", 12)
        )
        self.input_box.insert("1.0", "最進有點忙，晚上在來寫程式。")
        self.input_box.pack(fill="both", expand=False, padx=10)

        # ── Submit button ──────────────────────────────────────────────
        self.submit_btn = ttk.Button(
            self, text="送出校正", command=self._on_submit
        )
        self.submit_btn.pack(**pad)

        # ── Status bar ────────────────────────────────────────────────
        self.status_var = tk.StringVar(value="就緒")
        status_bar = tk.Label(
            self, textvariable=self.status_var,
            anchor="w", relief="sunken", fg="gray"
        )
        status_bar.pack(fill="x", padx=10)

        # ── Result section ────────────────────────────────────────────
        tk.Label(self, text="校正結果：", anchor="w").pack(fill="x", **pad)

        self.result_box = scrolledtext.ScrolledText(
            self, height=12, wrap=tk.WORD,
            font=("Arial", 12), state="disabled", bg="#f5f5f5"
        )
        self.result_box.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    # ── Callbacks ──────────────────────────────────────────────────────

    def _on_submit(self):
        text = self.input_box.get("1.0", "end").strip()
        if not text:
            self._set_status("請先輸入文字")
            return

        self.submit_btn.config(state="disabled")
        self._set_result("")
        self._set_status("準備中...")

        thread = threading.Thread(
            target=run_ckip,
            args=(text, self._set_result_threadsafe, self._set_status_threadsafe),
            daemon=True,
        )
        thread.start()

    def _set_result(self, text: str):
        self.result_box.config(state="normal")
        self.result_box.delete("1.0", "end")
        self.result_box.insert("1.0", text)
        self.result_box.config(state="disabled")
        if not text:
            self.submit_btn.config(state="normal")
        else:
            self.submit_btn.config(state="normal")

    def _set_status(self, msg: str):
        self.status_var.set(msg)

    # Thread-safe versions using `after`
    def _set_result_threadsafe(self, text: str):
        self.after(0, self._set_result, text)

    def _set_status_threadsafe(self, msg: str):
        self.after(0, self._set_status, msg)


if __name__ == "__main__":
    app = CKIPApp()
    app.mainloop()
