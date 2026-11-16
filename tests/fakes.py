"""Scripted stand-in for Ollama, shared by the tests."""


class FakeOllama:
    """Replaces agent.ollama_stream and replays queued replies in order."""

    def __init__(self):
        self.replies = []
        self.requests = []

    def queue(self, *replies):
        self.replies.extend(replies)

    def __call__(self, messages, tools=None, model=None, options=None):
        self.requests.append({"messages": list(messages), "tools": tools, "model": model, "options": options})
        return self._stream(self.replies.pop(0))

    async def _stream(self, reply):
        if isinstance(reply, Exception):
            raise reply
        content = reply.get("content", "")
        if content:
            words = content.split(" ")
            for i, word in enumerate(words):
                yield ("content", word if i == len(words) - 1 else word + " ")
        yield ("message", {**reply, "content": content})


def text_reply(text, thinking=""):
    return {"role": "assistant", "content": text, "thinking": thinking}


def tool_reply(name, **arguments):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": name, "arguments": arguments}}],
    }
