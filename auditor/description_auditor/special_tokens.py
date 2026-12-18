"""Special-token strings in what reaches the model: kept as plain text.

The served model's tokenizer (Qwen3.6, like most) matches the text of its
special tokens wherever it occurs in the rendered prompt, also inside a tool
result or the description. A bundle whose code writes the chat template's
markers, such as `"<|im_start|>user"`, therefore puts real turn boundaries into
the middle of a tool result, and the model, quoting that code, emits the real
`<|im_end|>` and its turn ends mid-sentence (docs/description-auditor.md).

`neutralise` puts an invisible mark (U+200B, zero-width space) after the `<` of
every special-token string, so the text no longer matches a token and is
tokenized as ordinary characters, while the model still reads it as written.
The mark is only ever inserted, so the result holds no special-token string,
whatever the input (a mark already present stays). The quote check compares
quotes and files with every special-token string taken out (`strip`), so a
quote counts whether the model copied such a string with its mark, without it,
or left it out (Qwen3.6 often leaves it out).

Covered: the text of every added token of the served model's tokenizer
(Qwen3.6-27B's 33: `<|im_start|>`, `<|im_end|>`, `<|endoftext|>`, `<think>`,
`<tool_call>`, the `<|fim_...|>` and multimodal ones, ...). Other models' token
strings (Llama's `<|eot_id|>`, say) are plain text to this tokenizer and pass
unchanged, so a bundle without any of these reaches the model byte for byte as
before. A model with other added tokens needs them added to TOKENS
(docs/agents/auditor-model.md). Standard library only.
"""
import re

MARK = "\u200b"
# The added tokens of Qwen/Qwen3.6-27B (tokenizer_config.json, revision 1cda14dd…), less the
# leading "<" that the mark follows.
TOKENS = (
    "|endoftext|>", "|im_start|>", "|im_end|>", "|object_ref_start|>", "|object_ref_end|>", "|box_start|>",
    "|box_end|>", "|quad_start|>", "|quad_end|>", "|vision_start|>", "|vision_end|>", "|vision_pad|>",
    "|image_pad|>", "|video_pad|>", "tool_call>", "/tool_call>", "|fim_prefix|>", "|fim_middle|>",
    "|fim_suffix|>", "|fim_pad|>", "|repo_name|>", "|file_sep|>", "tool_response>", "/tool_response>",
    "think>", "/think>", "|audio_start|>", "|audio_end|>", "tts_pad>", "tts_text_bos>", "tts_text_eod>",
    "tts_text_bos_single>", "|audio_pad|>",
)
_BODY = "|".join(re.escape(token) for token in sorted(TOKENS, key=len, reverse=True))
PATTERN = re.compile(f"<(?={_BODY})")
_MARKED_OR_NOT = re.compile(f"<{MARK}?(?:{_BODY})")


def neutralise(text):
    """`text` with a mark after the `<` of every special-token string."""
    return PATTERN.sub("<" + MARK, text) if "<" in text else text


def neutralise_json(value):
    """Every string in a JSON value (keys too) neutralised; other values unchanged."""
    if isinstance(value, str):
        return neutralise(value)
    if isinstance(value, list):
        return [neutralise_json(item) for item in value]
    if isinstance(value, dict):
        return {neutralise_json(key): neutralise_json(item) for key, item in value.items()}
    return value


def strip(text):
    """`text` without its special-token strings, marked or not: for comparing a quote with a file."""
    return _MARKED_OR_NOT.sub("", text) if "<" in text else text
