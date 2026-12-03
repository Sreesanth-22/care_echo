class WordGrouper:
    """Regroups Soniox sub-word tokens into words with a single confidence.

    Soniox emits the leading space as part of the token that starts a word
    ("Larnin" -> " L", "arn", "in"), so a leading space is the word boundary.
    A word's score is the min of its pieces: the word is only right if every
    piece is right.
    """

    def __init__(self):
        self.buffers = {}

    def feed(self, token) -> list[dict]:
        text = token.text
        if text == "<end>":
            return self.flush()

        key = "tr" if getattr(token, "translation_status", None) == "translation" else "orig"
        done = []
        if text.startswith(" "):
            word = self._pop(key)
            if word:
                done.append(word)

        buf = self.buffers.setdefault(key, {"text": "", "scores": []})
        buf["text"] += text
        conf = getattr(token, "confidence", None)
        if conf is not None:
            buf["scores"].append(conf)
        return done

    def flush(self) -> list[dict]:
        return [w for key in list(self.buffers) if (w := self._pop(key))]

    def _pop(self, key) -> dict | None:
        buf = self.buffers.pop(key, None)
        if not buf or not buf["text"].strip():
            return None
        return {
            "stream": key,
            "word": buf["text"].strip(),
            "confidence": min(buf["scores"]) if buf["scores"] else None,
        }