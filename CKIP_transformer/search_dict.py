'''
搜尋教育部重編國語辭典修訂本
'''

import argparse
import re
import sys
import time

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait


SEARCH_URL = "https://dict.concised.moe.edu.tw/search.jsp?md=1"


def build_driver() -> webdriver.Chrome:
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
	return driver



def xpath_literal(text: str) -> str:
	if "'" not in text:
		return f"'{text}'"
	if '"' not in text:
		return f'"{text}"'
	parts = text.split("'")
	return "concat(" + ", ".join([f"'{part}'" for part in parts[:-1]] + ["\"'\"", f"'{parts[-1]}'"]) + ")"


def format_definition_text(text: str) -> str:
	return re.sub(r"([。！？；])\s*例(?![:：])", r"\1 例：", text)


def extract_entry_text(driver: webdriver.Chrome) -> str:
	body_text = driver.find_element(By.TAG_NAME, "body").text.strip()
	lines = [line.strip() for line in body_text.splitlines()]
	normalize = lambda text: text.replace(" ", "").replace("\u3000", "")
	field_names = ("注音", "漢語拼音", "釋義")

	def is_field_label(text: str) -> str:
		normalized = normalize(text)
		for field_name in field_names:
			if normalized.startswith(field_name):
				return field_name
		return ""

	fields = []
	index = 0
	while index < len(lines):
		label = is_field_label(lines[index])
		if label:
			value_index = index + 1
			while value_index < len(lines) and not lines[value_index].strip():
				value_index += 1

			value_lines = []
			while value_index < len(lines):
				current = lines[value_index].strip()
				if not current:
					if value_lines:
						break
					value_index += 1
					continue

				if is_field_label(current) or normalize(current) == "回頂端":
					break

				if current.startswith("中華民國教育部") or current.startswith("::: "):
					break

				value_lines.append(current)
				value_index += 1

				if label != "釋義" and value_lines:
					break

			if not value_lines:
				index = value_index
				continue

			if label == "釋義":
				fields.append("釋義：")
				fields.extend(
					f"{number}. {format_definition_text(value_line)}"
					for number, value_line in enumerate(value_lines, start=1)
				)
			else:
				fields.append(f"{label}：{' '.join(value_lines).strip()}")
			index = value_index
			continue

		index += 1

	if fields:
		return "\n".join(fields)

	return body_text


def search_dictionary(keyword: str) -> str:
	driver = build_driver()
	try:
		driver.get(SEARCH_URL)
		time.sleep(1)

		search_box = None
		for selector in (
			"input[aria-label='基本檢索']",
			"input[placeholder='輸入字詞']",
			"input[placeholder='關鍵字檢索']",
			"input[aria-label='關鍵字']",
			"input[type='text']",
			"textarea",
		):
			candidates = driver.find_elements(By.CSS_SELECTOR, selector)
			if candidates:
				search_box = candidates[0]
				break

		if search_box is None:
			raise RuntimeError("找不到關鍵字輸入框")

		search_box.clear()
		search_box.send_keys(keyword)

		search_button = None
		for selector in (
			"button",
			"input[type='submit']",
			"input[type='button']",
		):
			buttons = driver.find_elements(By.CSS_SELECTOR, selector)
			for button in buttons:
				label = (button.text or button.get_attribute("value") or "").strip()
				if label in {"檢索", "搜尋", "查詢"}:
					search_button = button
					break
			if search_button is not None:
				break

		if search_button is None:
			raise RuntimeError("找不到搜尋按鈕")

		search_button.click()

		WebDriverWait(driver, 20).until(
			lambda d: "/dictView.jsp" in d.current_url or "word=" in d.current_url
		)
		time.sleep(0.5)

		if "/dictView.jsp" not in driver.current_url:
			if "word=" not in driver.current_url:
				raise RuntimeError(f"查無結果：{keyword}")

			exact_match = driver.find_elements(
				By.XPATH,
				f"//table//a[normalize-space()={xpath_literal(keyword)}]",
			)
			if not exact_match:
				raise RuntimeError(f"找不到精確詞條：{keyword}")

			exact_match[0].click()
			WebDriverWait(driver, 20).until(lambda d: "/dictView.jsp" in d.current_url)
			time.sleep(0.5)

		return extract_entry_text(driver)
	finally:
		driver.quit()


def main() -> int:
	parser = argparse.ArgumentParser(description="搜尋教育部重編國語辭典修訂本並列印結果")
	parser.add_argument("keyword", nargs="?", help="要查詢的關鍵字")
	args = parser.parse_args()

	keyword = args.keyword or input("請輸入要查詢的關鍵字：").strip()
	if not keyword:
		print("未提供關鍵字")
		return 1

	try:
		result = search_dictionary(keyword)
		print(result)
		return 0
	except Exception as exc:
		print(f"[錯誤] {exc}")
		return 1


if __name__ == "__main__":
	sys.exit(main())
