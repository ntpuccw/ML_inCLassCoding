'''
ckip_transformer.py 主要做兩件事：
1. 使用 CkipWordSegmenter 與 CkipPosTagger 對輸入的中文句子進行斷詞與詞性標註。
2. 針對中文中容易混淆的詞彙（如 "再", "在", "的", "得", "地"）進行規則式檢查，
	提供可能的修正建議。
'''

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from ckip_transformers.nlp import CkipPosTagger, CkipWordSegmenter  # type: ignore[import-not-found]

import warnings
warnings.filterwarnings("ignore", category=UserWarning)
warnings.filterwarnings("ignore", category=FutureWarning)
#  create simple data-holding classes.
@dataclass
class TaggedToken:
	word: str
	pos: str


@dataclass
class Suggestion:
	index: int
	original: str
	suggested: str
	confidence: float
	reason: str
	context: str


class CkipPosSorter:
	"""Use CKIP Transformers to group words by coarse POS categories."""

	def __init__(self, model: str = "albert-base"):
		self.ws_driver = CkipWordSegmenter(model=model)
		self.pos_driver = CkipPosTagger(model=model)

	@staticmethod
	def _to_category(tag: str) -> str | None:
		# CKIP tags are detailed; we map them into four coarse groups first.
		if tag.startswith("VH"):
			return "形容詞"
		if tag.startswith("N"):
			return "名詞"
		if tag.startswith("V"):
			return "動詞"
		if tag.startswith("D"):
			return "副詞"
		return None

	def tag_sentences(self, sentences: List[str]) -> List[List[TaggedToken]]:
		ws_results = self.ws_driver(sentences)
		pos_results = self.pos_driver(ws_results)

		tagged_sentences: List[List[TaggedToken]] = []
		for words, tags in zip(ws_results, pos_results):
			tagged_sentences.append([
				TaggedToken(word=word, pos=tag) for word, tag in zip(words, tags)
			])
		return tagged_sentences

	def sort_pos(self, sentence: str) -> Dict[str, List[TaggedToken]]:
		tagged = self.tag_sentences([sentence])[0]
		return self.sort_tagged_tokens(tagged)

	def sort_tagged_tokens(self, tagged: List[TaggedToken]) -> Dict[str, List[TaggedToken]]:
		grouped: Dict[str, List[TaggedToken]] = {
			"形容詞": [],
			"名詞": [],
			"動詞": [],
			"副詞": [],
		}

		for token in tagged:
			category = self._to_category(token.pos)
			if category:
				grouped[category].append(token)

		return grouped

	def to_category(self, pos_tag: str) -> str | None:
		return self._to_category(pos_tag)


class RuleBasedChecker:
	'''
	A rule-based checker for common Chinese word confusions, 
	using CKIP Transformers for POS tagging.
	'''
	def __init__(self, model: str = "albert-base"):
		self.sorter = CkipPosSorter(model=model)

	def analyze(self, sentence: str) -> Tuple[Dict[str, List[TaggedToken]], List[Suggestion]]:
		tagged = self.sorter.tag_sentences([sentence])[0]
		grouped = self.sorter.sort_tagged_tokens(tagged)
		suggestions = self._check_confusions(tagged)
		return grouped, suggestions

	def corrected_candidate(
		self,
		sentence: str,
		confidence_threshold: float = 0.81,
	) -> Tuple[str, List[Suggestion], List[Suggestion]]:
		tagged = self.sorter.tag_sentences([sentence])[0]
		suggestions = self._check_confusions(tagged)
		high_confidence = [
			suggestion for suggestion in suggestions if suggestion.confidence >= confidence_threshold
		]

		words = [token.word for token in tagged]
		for suggestion in high_confidence:
			if 0 <= suggestion.index < len(words) and words[suggestion.index] == suggestion.original:
				words[suggestion.index] = suggestion.suggested

		return "".join(words), high_confidence, suggestions

	def _check_confusions(self, tagged: List[TaggedToken]) -> List[Suggestion]:
		suggestions: List[Suggestion] = []

		for index, token in enumerate(tagged):
			word = token.word
			if word not in {"再", "在", "的", "得", "地"}:
				continue

			prev_token = tagged[index - 1] if index > 0 else None
			next_token = tagged[index + 1] if index + 1 < len(tagged) else None

			prev_category = self.sorter.to_category(prev_token.pos) if prev_token else None
			next_category = self.sorter.to_category(next_token.pos) if next_token else None

			if word == "再":
				if next_category == "名詞":
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="在",
							confidence=0.90,
							reason="「再」通常修飾動作或狀態；後面接名詞時常見誤用，可考慮改為「在」。",
						)
					)

			elif word == "在":
				future_markers = {"會", "要", "想", "將", "可", "可以", "可能", "打算", "希望"}
				if (
					next_category in {"動詞", "形容詞", "副詞"}
					# and prev_token is not None
					# and prev_token.word in future_markers
				):
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="再",
							confidence=0.86,
							reason="未來或再次語氣下，常用「再 + 動詞/形容詞」；此處可考慮「再」。",
						)
					)

			elif word == "的":
				if prev_category in {"動詞", "形容詞"} and next_category in {"形容詞", "副詞"}:
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="得",
							confidence=0.82,
							reason="「動詞/形容詞 + 得 + 補語」較常見；此處可考慮「得」。",
						)
					)
				elif prev_category in {"形容詞", "副詞"} and next_category in {"動詞", "形容詞"}:
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="地",
							confidence=0.84,
							reason="「修飾語 + 地 + 動詞/形容詞」較常見；此處可考慮「地」。",
						)
					)

			elif word == "得":
				if next_category == "名詞":
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="的",
							confidence=0.88,
							reason="「的」較常連接修飾語與名詞；後面是名詞時可優先考慮「的」。",
						)
					)
				elif prev_category in {"形容詞", "副詞"} and next_category in {"動詞", "形容詞"}:
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="地",
							confidence=0.83,
							reason="若用來修飾後方動作，通常為「地」；此處可考慮改為「地」。",
						)
					)

			elif word == "地":
				if next_category == "名詞":
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="的",
							confidence=0.88,
							reason="後面若是名詞，通常使用「的」；此處可考慮改為「的」。",
						)
					)
				elif prev_category in {"動詞", "形容詞"} and next_category in {"動詞", "形容詞", "副詞"}:
					suggestions.append(
						self._make_suggestion(
							index=index,
							tagged=tagged,
							suggested="得",
							confidence=0.82,
							reason="「得」常接在動詞/形容詞後引出補語；此處可考慮「得」。",
						)
					)

		return suggestions

	@staticmethod
	def _make_suggestion(
		index: int,
		tagged: List[TaggedToken],
		suggested: str,
		confidence: float,
		reason: str,
	) -> Suggestion:
		prev_word = tagged[index - 1].word if index > 0 else ""
		curr_word = tagged[index].word
		next_word = tagged[index + 1].word if index + 1 < len(tagged) else ""
		context = f"{prev_word}[{curr_word}->{suggested}]{next_word}"
		return Suggestion(
			index=index,
			original=curr_word,
			suggested=suggested,
			confidence=confidence,
			reason=reason,
			context=context,
		)


def print_sorted_pos(sentence: str) -> None:
	checker = RuleBasedChecker()
	grouped, suggestions = checker.analyze(sentence)
	candidate, applied_suggestions, _ = checker.corrected_candidate(sentence)
	tagged = checker.sorter.tag_sentences([sentence])[0]

	print(f"輸入句子: {sentence}")

	pos_line = "\u3000".join(f"{token.word}({token.pos})" for token in tagged)
	print(f'\nPOS標記: {pos_line}\n')

	
	for category in ("形容詞", "名詞", "動詞", "副詞"):
		tokens = grouped[category]
		token_text = "、".join(f"{token.word}({token.pos})" for token in tokens) or "無"
		print(f"{category}: {token_text}")

	print("\n可能的混淆字建議:")
	if not suggestions:
		print("無")
	else:
		for number, suggestion in enumerate(suggestions, start=1):
			print(
				f"{number}. 第 {suggestion.index} 個詞: {suggestion.original} -> {suggestion.suggested} | "
				f"信心 {suggestion.confidence:.2f} | {suggestion.reason} | 上下文: {suggestion.context}"
			)

	print("\n高信心修正候選句:")
	print(candidate)
	print(f"已套用 {len(applied_suggestions)} 個高信心建議 (threshold=0.85)")


def print_pos_inline(sentence: str) -> None:
	"""Display POS tags in inline format: 他(Nh)　跑(VA)　的(DE)　很(D)　快(VH)"""
	checker = RuleBasedChecker()
	tagged = checker.sorter.tag_sentences([sentence])[0]
	pos_line = "\u3000".join(f"{token.word}({token.pos})" for token in tagged)
	print(pos_line)


if __name__ == "__main__":
	sample = "他跑的很快，贏得了比賽開心的笑的很大聲。"
	# sample = '最近有點忙，晚上在去寫程式。'
	print_sorted_pos(sample)
	# print_pos_inline(sample)
	
