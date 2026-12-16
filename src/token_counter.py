"""Offline o200k_base estimates for text and tool requests."""

import json
from importlib.metadata import version
from pathlib import Path
from functools import lru_cache

import tiktoken
from tiktoken.load import load_tiktoken_bpe

ASSET_URL = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
ASSET = Path(__file__).resolve().parents[1] / "results" / "o200k_base.tiktoken"
ASSET_HASH = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"

# o200k_base pattern from tiktoken_ext.openai_public (OpenAI, MIT).
PATTERN = "|".join([
    r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
    r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
    r"\p{N}{1,3}", r" ?[^\s\p{L}\p{N}]+[\r\n/]*", r"\s*[\r\n]+", r"\s+(?!\S)", r"\s+",
])


@lru_cache(maxsize=2)
def _load_encoding(path):
    if not path.is_file():
        raise ValueError(f"缺少本地分词词表 {path}，请按 README 下载；未自动联网。")
    ranks = load_tiktoken_bpe(str(path), expected_hash=ASSET_HASH)
    return tiktoken.Encoding(
        name="o200k_base", pat_str=PATTERN, mergeable_ranks=ranks,
        special_tokens={"<|endoftext|>": 199999, "<|endofprompt|>": 200018},
    )


class TokenCounter:
    def __init__(self, model="deepseek-flash", asset_path=ASSET):
        self.model = model
        self._encoding = _load_encoding(Path(asset_path).resolve())
        self.version = version("tiktoken")

    def count_text(self, text):
        return len(self._encoding.encode_ordinary(text))

    def count_messages(self, messages):
        return 2 + sum(
            4 + self.count_text(message["role"]) + self.count_text(message["content"])
            for message in messages
        )

    def count_tool_request(self, messages, tools):
        """Approximate the whole request, including null content and nested fields."""
        payload = {"messages": messages, "tools": tools, "tool_choice": "auto"}
        return self.count_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                                          allow_nan=False))

    def info(self):
        return {
            "name": "tiktoken:o200k_base",
            "version": self.version,
            "method": "BPE(role) + BPE(content) + 4 tokens per message + 2-token primer",
            "model": self.model,
            "limitations": "通用文本近似估算，未加载此模型的专用 tokenizer 或服务端消息模板。",
        }
