"""Input validation for authenticated UOMS chatbot requests."""


class ValidationError(ValueError):
    pass


def validate_conversation(message, history):
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 1000:
        raise ValidationError("Message must contain 1 to 1000 characters.")
    if history is None:
        history = []
    if not isinstance(history, list) or len(history) > 10:
        raise ValidationError("Conversation history must contain at most 10 messages.")
    cleaned = []
    total_chars = len(message.strip())
    for item in history:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            raise ValidationError("History may contain only user and assistant messages.")
        content = item.get("content")
        if not isinstance(content, str) or not content.strip() or len(content.strip()) > 900:
            raise ValidationError("Each history message must contain 1 to 900 characters.")
        total_chars += len(content.strip())
        cleaned.append({"role": item["role"], "content": content.strip()})
    if total_chars > 5000:
        raise ValidationError("The conversation is too long. Start a new conversation.")
    return message.strip(), cleaned
