class TokenParser:
    def __init__(self):
        self.original_tokens = []
        self.translated_tokens = []
        self.original_partial = ""
        self.translated_partial = ""
        self.current_speaker = None

    def start_event(self):
        """Soniox resends its whole non-final hypothesis in every event, so the
        previous event's unconfirmed text must be thrown away, not appended to.
        Called once per event, before that event's tokens are fed."""
        self.original_partial = ""
        self.translated_partial = ""

    def pending(self) -> dict:
        """The line as it currently reads: confirmed tokens + this event's
        unconfirmed tail. Empty strings mean there is nothing in flight."""
        return {
            "original": "".join(self.original_tokens).strip() + self.original_partial,
            "translated": "".join(self.translated_tokens).strip() + self.translated_partial,
        }

    def feed(self, token) -> dict | None:
        status = getattr(token, "translation_status", None)
        is_translation = status == "translation"
        # Tokens already in the target language (English) carry translation_status="none"
        # and have no companion "translation" token; mirror them to both channels so
        # code-mixed English phrases are preserved in the English translation.
        is_untranslated_target = status == "none" or (
            status is None and getattr(token, "language", None) == "en"
        )
        speaker = getattr(token, "speaker", None)
        if speaker is not None:
            self.current_speaker = str(speaker)

        if token.text == "<end>":
            original = ("".join(self.original_tokens) + self.original_partial).strip()
            translated = ("".join(self.translated_tokens) + self.translated_partial).strip()
            speaker_id = self.current_speaker
            self.original_tokens = []
            self.translated_tokens = []
            self.original_partial = ""
            self.translated_partial = ""
            self.current_speaker = None
            if original or translated:
                out = {
                    "type": "final",
                    "original": original,
                    "translated": translated or original,
                }
                if speaker_id is not None:
                    out["speaker"] = speaker_id
                return out
            return None

        is_final = token.is_final if hasattr(token, "is_final") else True
        if is_final:
            # Confirming text also drops this channel's unconfirmed tail. Soniox
            # sends its finalized prefix before the hypothesis, so this rarely
            # fires — but if a final ever lands after a non-final in the same
            # event, pending() would otherwise show the fragment twice.
            if is_translation:
                self.translated_tokens.append(token.text)
                self.translated_partial = ""
            else:
                self.original_tokens.append(token.text)
                self.original_partial = ""
                if is_untranslated_target:
                    self.translated_tokens.append(token.text)
                    self.translated_partial = ""
            return None

        # Unconfirmed token — Soniox may still revise it. Accumulate within this
        # event only; start_event() drops it when the next hypothesis arrives.
        if is_translation:
            self.translated_partial += token.text
        else:
            self.original_partial += token.text
            if is_untranslated_target:
                self.translated_partial += token.text

        return None

    def flush(self) -> dict | None:
        original = ("".join(self.original_tokens) + self.original_partial).strip()
        translated = ("".join(self.translated_tokens) + self.translated_partial).strip()
        speaker_id = self.current_speaker
        self.original_tokens = []
        self.translated_tokens = []
        self.original_partial = ""
        self.translated_partial = ""
        self.current_speaker = None
        if original or translated:
            out = {
                "type": "final",
                "original": original,
                "translated": translated or original,
            }
            if speaker_id is not None:
                out["speaker"] = speaker_id
            return out
        return None
