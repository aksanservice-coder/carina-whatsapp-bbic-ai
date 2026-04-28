import re


class TextCleanupService:
    def clean(self, raw_text: str) -> str:
        if not raw_text or not raw_text.strip():
            return ""

        # Safe cleanup only: normalize whitespace and punctuation spacing.
        # No facts are added or removed.
        text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
        lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
        lines = [line for line in lines if line]
        clean_text = " ".join(lines)

        clean_text = re.sub(r"\s+([,.;:!?])", r"\1", clean_text)
        clean_text = re.sub(r"([,;:!?])([^\s])", r"\1 \2", clean_text)
        clean_text = re.sub(r"\.([A-Za-z])", r". \1", clean_text)
        clean_text = re.sub(r"\s+", " ", clean_text).strip()

        return clean_text
