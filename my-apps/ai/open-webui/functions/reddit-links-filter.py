"""Tell the model to open Reddit links through the self-hosted Redlib; reddit.com refuses the page fetch."""

HINT = (
    "To read a Reddit page, call fetch_url with the host replaced by reddit.vanillax.me and the path unchanged. "
    "Example: https://www.reddit.com/r/x/comments/1/ becomes https://reddit.vanillax.me/r/x/comments/1/. "
    "Do this first for any reddit.com link, including links from web search. "
    "Do not fetch reddit.com directly."
)


class Filter:
    async def inlet(self, body: dict) -> dict:
        messages = body.setdefault("messages", [])
        if messages and messages[0].get("role") == "system":
            content = messages[0].get("content") or ""
            if isinstance(content, list):
                messages[0]["content"] = [*content, {"type": "text", "text": HINT}]
            else:
                messages[0]["content"] = f"{content}\n\n{HINT}".strip()
        else:
            messages.insert(0, {"role": "system", "content": HINT})
        return body
