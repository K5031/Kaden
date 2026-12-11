"""Core for the Anthropic Messages API (official `anthropic` SDK)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import anthropic
import httpx2

from kaden.api import (
    JSON,
    Block,
    Completed,
    Core,
    CoreError,
    CoreEvent,
    Document,
    File,
    Image,
    InferenceRequest,
    InstancePaths,
    Message,
    ModelInfo,
    OperationResult,
    Reasoning,
    ReasoningDelta,
    Role,
    ServerToolUse,
    StopReason,
    Text,
    TextDelta,
    ToolCall,
    ToolCallDelta,
    ToolResult,
    ToolSpec,
    TransientCoreError,
    Usage,
    UsageReport,
    attached_at,
    attachment_text,
    read_key,
)
from kaden.core._common import (
    ERROR_STATUSES,
    ModelConfig,
    assistant_message,
    configured,
    merged_configs,
    model_configs,
    operation_text,
    parse_arguments,
    request_options,
    result_text,
    server_tool_text,
    status_error,
    transport_error,
)

PROVIDER = "anthropic"
logger = logging.getLogger(__name__)
_THINKING = ("thinking", "redacted_thinking")
# Models that always think (Opus 5.x, Sonnet 5.x, Haiku 5.x, Fable, Mythos) hide their
# reasoning and their notes between tool calls unless asked: the stream goes quiet for the
# whole thought, then the answer arrives at once. Kaden asks for a summary of both.
_ALWAYS_THINKS = re.compile(r"claude-(?:(?:opus|sonnet|haiku)-5|fable|mythos)\b")
SHOWN_THINKING = {"type": "adaptive", "display": "summarized"}
# Sonnet 5.5 refuses {"type": "disabled"} and turns thinking off with "between_tools" (no
# thinking before the answer; updates between tool calls come back as thinking blocks);
# no other model takes "between_tools".
_THINKING_OFF_BETWEEN_TOOLS = re.compile(r"claude-sonnet-5-5\b")
# Models whose thinking is always on: "disabled" and "between_tools" are refused alike, so
# thinking off is the least of it: adaptive, at effort low (unless effort is configured).
_THINKING_ALWAYS_ON = re.compile(r"claude-(?:opus-5-5|fable|mythos)\b")
_THINKING_OFF = {"type": "disabled"}
_INVALID_ID_CHARS = re.compile(r"[^a-zA-Z0-9_-]")  # ids from other providers may break the API
_TRANSIENT_ERROR_TYPES = {"rate_limit_error", "overloaded_error", "api_error", "timeout_error"}
_STOP_REASONS = {
    "tool_use": StopReason.TOOL_USE,
    "max_tokens": StopReason.MAX_TOKENS,
    "model_context_window_exceeded": StopReason.MAX_TOKENS,
    "refusal": StopReason.REFUSAL,
    "pause_turn": StopReason.MAX_TOKENS,  # still paused after MAX_CONTINUATIONS: cut short
}

# Anthropic's own web search (Core.list_tools): run on Anthropic's side, $10 per 1 000
# searches. Models with dynamic filtering take the newer version.
WEB_SEARCH = ToolSpec(
    "WebSearch",
    "Search the web for anything recent or that you are not sure of. Anthropic runs the "
    "search; link the pages your answer relies on.",
    {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    read_only=True,
)
MAX_SEARCHES = 5  # per request
SEARCH_USD = 0.01
# Automatic prompt caching: the API marks the end of each request, so the next one reads
# the conversation so far at the cached price and writes only what was added.
CACHED = {"type": "ephemeral"}
# What writing the cache costs on top of the input price, as a share of it, by lifetime.
_WRITE_PREMIUM = {"1h": 1.0}
_WRITE_PREMIUM_DEFAULT = 0.25  # five minutes
MAX_CONTINUATIONS = 5  # of a turn the API paused (pause_turn)
_DYNAMIC_FILTERING = ("claude-opus-5", "claude-fable-5", "claude-opus-4-8", "claude-opus-4-7",
                      "claude-opus-4-6", "claude-sonnet-5", "claude-sonnet-4-6")
_SEARCH_OFF = ("web search is not enabled", "web search is disabled")
# What a 400 about a server tool block sent back names: such a block's id, or its type.
_SERVER_BLOCK_ERROR = ("srvtoolu_", "server_tool_use", "web_search_tool_result",
                       "web_fetch_tool_result", "code_execution_tool_result")
_SHOWN = ("web_search", "web_fetch")  # server tools shown as steps; the filtering code is not


# USD per million tokens: input, output, cache read; from Anthropic's price list of
# 2026-12-10, as the API does not report prices. Configured `models` entries override them
# field by field. Haiku 5.5 uses its rates for prompts over 100K tokens, so the cost budget
# errs high.
_PRICES = {
    model_id: ModelConfig(input_usd_per_mtok=i, output_usd_per_mtok=o,
                          cached_input_usd_per_mtok=c)
    for model_id, i, o, c in (
        ("claude-fable-5-2", 8.0, 40.0, 0.20),
        ("claude-mythos-5-2", 8.0, 40.0, 0.20),
        ("claude-fable-5-1", 10.0, 50.0, 0.25),
        ("claude-mythos-5-1", 10.0, 50.0, 0.25),
        ("claude-fable-5", 10.0, 50.0, 1.0),
        ("claude-mythos-5", 10.0, 50.0, 1.0),
        ("claude-opus-5-5", 4.0, 20.0, 0.20),
        ("claude-opus-5", 5.0, 25.0, 0.50),
        ("claude-opus-4-8", 5.0, 25.0, 0.50),
        ("claude-opus-4-7", 5.0, 25.0, 0.50),
        ("claude-opus-4-6", 5.0, 25.0, 0.50),
        ("claude-sonnet-5-5", 2.0, 10.0, 0.10),
        ("claude-sonnet-5", 2.0, 10.0, 0.20),
        ("claude-sonnet-4-6", 3.0, 15.0, 0.30),
        ("claude-haiku-5-5", 0.50, 2.50, 0.05),
        ("claude-haiku-4-5-20251001", 1.0, 5.0, 0.10),
    )
}


def _thinking_as_taken(model: str, body: dict[str, Any]) -> dict[str, Any]:
    """The options with thinking off said as `model` takes it, in any request: upkeep's
    (maintenance_options), or a turn's if the user's options say so."""
    if body.get("thinking") != _THINKING_OFF:
        return body
    if _THINKING_OFF_BETWEEN_TOOLS.match(model):
        taken = {**body, "thinking": {"type": "between_tools"}}
        configured = body.get("output_config", {})
        if configured.get("effort") in ("xhigh", "max"):  # refused above high with it
            taken["output_config"] = {**configured, "effort": "high"}
        return taken
    if _THINKING_ALWAYS_ON.match(model):
        configured = body.get("output_config", {})
        return {**body, "thinking": {"type": "adaptive"},
                "output_config": {"effort": "low", **configured}}
    return body


def _thinking_shown(model: str, body: dict[str, Any]) -> dict[str, Any]:
    """The request options, asking an always-thinking model to stream a summary of its
    thinking unless the configuration says otherwise about thinking."""
    if "thinking" in body or not _ALWAYS_THINKS.match(model):
        return body
    return {**body, "thinking": dict(SHOWN_THINKING)}


def _cached(body: dict[str, Any], request: InferenceRequest) -> dict[str, Any]:
    """The request options with the conversation cached, unless the configuration says
    how. The runtime's one-off requests are left alone: nothing reads what they write."""
    if "cache_control" in body or request.maintenance:
        return body
    return {**body, "cache_control": dict(CACHED)}


def factory(options: dict[str, Any], paths: InstancePaths) -> AnthropicCore:
    """Options: api_key (default ANTHROPIC_API_KEY), base_url, options, maintenance_options,
    models, default_max_tokens; see AnthropicCore."""
    return AnthropicCore(**options)


factory.display_name = "Claude"  # type: ignore[attr-defined]
factory.key_name = "ANTHROPIC_API_KEY"  # type: ignore[attr-defined]


class AnthropicCore(Core):
    """`options` are merged verbatim into every request body (thinking, temperature,
    tool_choice, ...); `models` adds per-model options, context windows and prices;
    `maintenance_options` are merged over both in the runtime's own one-off requests
    (InferenceRequest.maintenance), which leave out a `cache_control` from the others."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        client: anthropic.AsyncAnthropic | None = None,
        options: Mapping[str, Any] | None = None,
        maintenance_options: Mapping[str, Any] | None = None,
        models: Mapping[str, ModelConfig | Mapping[str, Any]] | None = None,
        default_max_tokens: int = 8192,
    ) -> None:
        if client is None and not (api_key or os.environ.get("ANTHROPIC_API_KEY")
                                   or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
            api_key = read_key("ANTHROPIC_API_KEY")
            if not api_key:
                raise ValueError("ANTHROPIC_API_KEY is not set")
        client = client or anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url)
        self._client = client.with_options(max_retries=0)  # the runtime owns retries
        self._options = dict(options or {})
        self._maintenance_options = dict(maintenance_options or {})
        self._models = merged_configs(_PRICES, model_configs(models))
        self._default_max_tokens = default_max_tokens
        self._search = True  # False once the account turned out to have it switched off
        # The ids of the server tool uses the API would not take back: they go as text.
        self._refused: set[str] = set()

    async def list_tools(self) -> Sequence[ToolSpec]:
        return [WEB_SEARCH] if self._search else []

    def _tools(self, specs: Sequence[ToolSpec], model: str, ours: bool) -> list[JSON]:
        """The request's tools. With `ours`, its WebSearch is this Core's (search was on
        when the runtime listed the tools): Anthropic's own while search is on, else left
        out, since nothing runs it. Otherwise a WebSearch is Kaden's, sent as it is."""
        tools = []
        for spec in specs:
            if spec.name != WEB_SEARCH.name or not ours:
                tools.append(to_tool(spec))
            elif self._search:
                tools.append(search_tool(model))
        return tools

    async def list_models(self) -> Sequence[ModelInfo]:
        try:
            return [
                configured(ModelInfo(
                    id=m.id,
                    name=m.display_name,
                    context_window=getattr(m, "max_input_tokens", None),
                    max_output_tokens=getattr(m, "max_tokens", None),
                    cache_ttl_s=self._cache_ttl(m.id),
                ), self._models.get(m.id))
                async for m in self._client.models.list()
                if getattr(m, "lifecycle", None) != "retired"
            ]
        except (anthropic.APIError, httpx2.TransportError) as e:
            raise _map_error(e) from e

    def _cache_ttl(self, model: str) -> float:
        """How long a turn stays cached: an hour when the options ask for it (_cached)."""
        control = request_options(self._options, self._models.get(model)).get("cache_control")
        return 3600.0 if isinstance(control, dict) and control.get("ttl") == "1h" else 300.0

    def _body(self, request: InferenceRequest, ours: bool
              ) -> tuple[list[JSON], list[JSON], str]:
        """The request's tools and turns as they go to the API, and the Prefix the
        answer's reasoning is bound to. `ours`: see _tools."""
        tools = self._tools(request.tools, request.model, ours)
        turns, bound = to_messages(request.messages, request.model, request.system, tools,
                                   search=self._search, refused=self._refused)
        return tools, turns, bound

    async def count_tokens(self, request: InferenceRequest) -> int:
        tools, turns, _ = self._body(request, self._search)
        params: dict[str, Any] = {"model": request.model, "messages": turns}
        if request.system:
            params["system"] = request.system
        if tools:
            params["tools"] = tools
        try:
            result = await self._client.messages.count_tokens(**params)
        except (anthropic.APIError, httpx2.TransportError) as e:
            raise _map_error(e) from e
        return result.input_tokens

    async def stream(self, request: InferenceRequest) -> AsyncIterator[CoreEvent]:
        ours = self._search  # the request's WebSearch is this Core's while search is on
        options = request_options(self._options, self._models.get(request.model))
        if request.maintenance:  # the conversations' cache setting is not for one-off requests
            options = ({k: v for k, v in options.items() if k != "cache_control"}
                       | self._maintenance_options)
        extra_body = _cached(_thinking_shown(request.model,
                                             _thinking_as_taken(request.model, options)),
                             request)
        paused: list[JSON] = []  # what the turn had when the API paused it, sent back

        def params() -> tuple[dict[str, Any], list[JSON], str]:
            """The request as it goes now, its turns, and the Prefix they bind."""
            tools, turns, bound = self._body(request, ours)
            body: dict[str, Any] = {
                "model": request.model,
                "messages": [*turns, *paused],
                "max_tokens": request.max_output_tokens or self._default_max_tokens,
                "extra_body": extra_body,
            }
            if request.system:
                body["system"] = request.system
            if tools:
                body["tools"] = tools
            return body, turns, bound

        turn = _Turn(request.model, "", self._write_premium(request.model, extra_body))
        try:
            for continuation in range(MAX_CONTINUATIONS + 1):
                body, turns, turn.bound = params()
                try:
                    response = await self._client.messages.create(**body, stream=True)
                except anthropic.BadRequestError as e:
                    # A 400 that says what the request can do without: once more, as the
                    # same request without it. Any other 400 is the request's own.
                    self._does_without(e, turns)
                    body, _, turn.bound = params()
                    response = await self._client.messages.create(**body, stream=True)
                async with response as events:
                    async for event in events:
                        for out in turn.feed(event):
                            yield out
                if not turn.finished:
                    raise TransientCoreError("stream ended before message_stop")
                if turn.stop_reason != "pause_turn" or continuation == MAX_CONTINUATIONS:
                    break
                # The API paused a long server-side turn: send it back to be continued.
                paused = [{"role": "assistant", "content": turn.content()}]
                turn.next_response()
        except (anthropic.APIError, httpx2.TransportError) as e:
            raise _map_error(e) from e
        done = turn.completed()
        if turn.sources_line:  # added by `completed`: streamed like the rest of the text
            yield TextDelta(turn.sources_line)
        yield done

    def _write_premium(self, model: str, body: dict[str, Any]) -> float:
        """USD per token written to the cache, beyond the input price it is counted at."""
        config = self._models.get(model)
        control = body.get("cache_control")
        if config is None or config.input_usd_per_mtok is None or not isinstance(control, dict):
            return 0.0
        share = _WRITE_PREMIUM.get(control.get("ttl", ""), _WRITE_PREMIUM_DEFAULT)
        return config.input_usd_per_mtok * share / 1_000_000

    def _does_without(self, error: anthropic.BadRequestError, turns: Sequence[JSON]) -> None:
        """Note what a 400 says the request can go again without: web search, switched
        off for the account, or the server tool blocks `turns` sent back as they came,
        which go as text from now on. Raises the error when it names neither. The API has
        no error code for either: its message says which."""
        body = error.body if isinstance(error.body, dict) else {}
        detail = body.get("error") if isinstance(body.get("error"), dict) else {}
        text = str(detail.get("message", error.message))
        replayed = {c["id"] for t in turns for c in t["content"]
                    if c.get("type") == "server_tool_use"}
        if self._search and any(m in text.lower() for m in _SEARCH_OFF):
            logger.warning("web search is switched off for this account; using Kaden's")
            self._search = False
        elif replayed and any(m in text for m in _SERVER_BLOCK_ERROR):
            logger.warning("earlier server tool blocks rejected, replaying them as text: %s",
                           error)
            self._refused |= replayed
        else:
            raise error

    async def aclose(self) -> None:
        await self._client.close()


@dataclass
class _Block:
    type: str
    raw: JSON  # the block as the API sent it, deltas applied: what a continuation resends
    parts: list[str] = field(default_factory=list)  # tool input JSON as it streamed
    bad: str | None = None  # that JSON, when it is not an object (ToolCall.raw_arguments)
    id: str = ""
    name: str = ""


class _Turn:
    """Accumulates raw stream events into Kaden events and the final message. A turn the
    API paused goes on in further responses (next_response), whose blocks follow."""

    def __init__(self, model: str, bound: str, write_premium_usd: float = 0.0) -> None:
        self.model = model
        self.bound = bound  # Prefix of the request: what this turn's reasoning is bound to
        self.write_premium_usd = write_premium_usd  # per token written to the cache
        self.blocks: list[_Block] = []
        self._index: dict[int, _Block] = {}  # this response's block indices
        self.counts = dict.fromkeys(("input_tokens", "output_tokens", "cache_read_input_tokens",
                                     "cache_creation_input_tokens", "web_search_requests"), 0)
        self._earlier = dict(self.counts)  # what earlier responses of the turn reported
        self.stop_reason: str | None = None
        self.finished = False

    def next_response(self) -> None:
        self._earlier = {k: self._earlier[k] + v for k, v in self.counts.items()}
        self.counts = dict.fromkeys(self.counts, 0)
        self._index = {}
        self.stop_reason, self.finished = None, False

    def feed(self, event: Any) -> list[CoreEvent]:
        match event.type:
            case "message_start":
                return [self._usage(event.message.usage)]
            case "content_block_start":
                return self._start(event.index, event.content_block)
            case "content_block_delta":
                return self._delta(self._index[event.index], event.delta)
            case "content_block_stop":
                b = self._index[event.index]
                if b.parts:  # the input is complete: as the API takes it back
                    b.raw["input"], b.bad = parse_arguments("".join(b.parts))
            case "message_delta":
                self.stop_reason = event.delta.stop_reason
                return [self._usage(event.usage)]
            case "message_stop":
                self.finished = True
        return []

    def _start(self, index: int, cb: Any) -> list[CoreEvent]:
        b = _Block(cb.type, cb.model_dump(exclude_none=True), id=getattr(cb, "id", "") or "",
                   name=getattr(cb, "name", "") or "")
        self._index[index] = b
        self.blocks.append(b)
        match cb.type:
            case "text" if cb.text:
                return [TextDelta(cb.text)]
            case "thinking" if cb.thinking:
                return [ReasoningDelta(cb.thinking)]
            case "tool_use" | "server_tool_use":  # a server tool shows as a step at once
                return [ToolCallDelta(b.id, b.name, "")]
        return []

    def _delta(self, b: _Block, delta: Any) -> list[CoreEvent]:
        match delta.type:
            case "text_delta":
                b.raw["text"] = b.raw.get("text", "") + delta.text
                return [TextDelta(delta.text)]
            case "thinking_delta":
                b.raw["thinking"] = b.raw.get("thinking", "") + delta.thinking
                return [ReasoningDelta(delta.thinking)]
            case "signature_delta":
                b.raw["signature"] = delta.signature
            case "citations_delta":
                b.raw.setdefault("citations", []).append(
                    delta.citation.model_dump(exclude_none=True))
            case "input_json_delta" if delta.partial_json:
                b.parts.append(delta.partial_json)
                return [ToolCallDelta(b.id, b.name, delta.partial_json)]
        return []

    def _usage(self, usage: Any) -> UsageReport:
        for key in self.counts:
            if (value := getattr(usage, key, None)) is not None:
                self.counts[key] = value
        server = getattr(usage, "server_tool_use", None)
        if server is not None and getattr(server, "web_search_requests", None) is not None:
            self.counts["web_search_requests"] = server.web_search_requests
        return UsageReport(self.usage())

    def usage(self) -> Usage:
        c = {k: self._earlier[k] + v for k, v in self.counts.items()}
        return Usage(
            input_tokens=(c["input_tokens"] + c["cache_read_input_tokens"]
                          + c["cache_creation_input_tokens"]),
            output_tokens=c["output_tokens"],
            cached_tokens=c["cache_read_input_tokens"],
            extra_cost_usd=(c["web_search_requests"] * SEARCH_USD
                            + c["cache_creation_input_tokens"] * self.write_premium_usd),
        )

    def content(self) -> list[JSON]:
        """The blocks so far as the API takes them back."""
        return [b.raw for b in self.blocks]

    def completed(self) -> Completed:
        blocks: list[Block] = []
        uses: dict[str, JSON] = {}  # server tool uses waiting for their result
        sources: dict[str, str] = {}  # cited page addresses -> titles, in citing order
        self.sources_line = ""
        # Every server-side block of the turn, in the order it came: they refer to each
        # other (dynamic filtering runs code that calls the search), so they are replayed
        # together, from the first use shown, which is put where they begin. The thinking
        # and text between them go with them, where they came: a thought is bound to
        # everything before it.
        answered = {b.raw["tool_use_id"] for b in self.blocks if b.type.endswith("_tool_result")
                    and "tool_use_id" in b.raw and b.type != "tool_result"}
        at = [i for i, b in enumerate(self.blocks)
              if b.type == "server_tool_use" and b.id in answered
              or b.type.endswith("_tool_result") and b.raw.get("tool_use_id") in answered
              and b.type != "tool_result"]
        # To the last thought after them too: it saw what came between as it came (text
        # with its citations).
        end = max((i for i, b in enumerate(self.blocks) if b.type in _THINKING
                   and at and i > at[0]), default=at[-1] if at else -1)
        within = range(at[0], max(end, at[-1]) + 1) if at else range(0)
        server = [self.blocks[i].raw for i in within
                  if i in at or self.blocks[i].type in _THINKING
                  or self.blocks[i].type == "text" and self.blocks[i].raw.get("text")]
        start = texts = 0  # where they begin among the blocks; the text blocks among them
        for n, b in enumerate(self.blocks):
            raw = b.raw
            if at and n == at[0]:
                start = len(blocks)
            match raw["type"]:
                case "text":
                    blocks.append(Text(raw["text"]))
                    texts += n in within and bool(raw["text"])
                    for citation in raw.get("citations", ()):
                        if url := citation.get("url"):
                            sources.setdefault(url, citation.get("title") or url)
                case "thinking":
                    state = {"provider": PROVIDER, "signature": raw.get("signature", ""),
                             "prefix": self.bound} | _riding(n in within)
                    blocks.append(Reasoning(raw.get("thinking", ""), state, self.model))
                case "redacted_thinking":
                    state = {"provider": PROVIDER, "redacted": raw["data"],
                             "prefix": self.bound} | _riding(n in within)
                    blocks.append(Reasoning("", state, self.model))
                case "tool_use":
                    blocks.append(ToolCall(raw["id"], raw["name"], raw.get("input", {}), b.bad))
                case "server_tool_use":
                    uses[raw["id"]] = raw
                case kind if kind.endswith("_tool_result") and raw.get("tool_use_id") in uses:
                    use = uses.pop(raw["tool_use_id"])
                    if use["name"] in _SHOWN or not any(isinstance(x, ServerToolUse)
                                                        for x in blocks):
                        blocks.append(_server_use(use, raw, self.model))
        shown = [i for i, x in enumerate(blocks) if isinstance(x, ServerToolUse)]
        if shown:
            blocks.insert(start, blocks.pop(shown[0]))
            shown[0] = start
        for n, i in enumerate(shown):
            state = {"provider": PROVIDER, "model": self.model,
                     "blocks": server if n == 0 else []}
            if n == 0:
                state |= {"prefix": self.bound, "texts": texts}
            blocks[i] = replace(blocks[i], state=state)
        # A turn paused more often than MAX_CONTINUATIONS ends with uses still running:
        # failed steps, without state, so they go back as text.
        blocks += [replace(_server_use(use, {}, self.model), content="Not finished: the "
                           "turn was paused too often.", is_error=True)
                   for use in uses.values()]
        if sources:
            links = " · ".join(f"[{title}]({url})" for url, title in sources.items())
            self.sources_line = f"\n\nSources: {links}"
            blocks.append(Text(self.sources_line))
        stop = _STOP_REASONS.get(self.stop_reason or "", StopReason.END_TURN)
        return Completed(assistant_message(blocks), self.usage(), stop)


def _server_use(use: JSON, result: JSON, model: str) -> ServerToolUse:
    """A tool Anthropic ran, from its use and result blocks, which are kept for replay."""
    name, query = use["name"], use.get("input", {})
    content = result.get("content")
    error = content.get("error_code") if isinstance(content, dict) else None
    if name == "web_search":
        summary = f"Searched the web for “{query.get('query', '')}”"
    elif name == "web_fetch":
        summary = f"Read {query.get('url', 'a page')}"
    elif "code_execution" in name:
        summary = "Ran code on Anthropic's side to sift the results"
    else:
        summary = f"Used {name} on Anthropic's side"
    if error is not None:
        readable = f"Failed: {error}"
    elif isinstance(content, list):
        readable = "\n".join(f"{item.get('title', '')}\n{item['url']}" for item in content
                             if isinstance(item, dict) and item.get("url"))
    elif isinstance(content, dict):
        readable = "\n".join(str(content[k]) for k in ("stdout", "stderr") if content.get(k))
    else:
        readable = ""
    return ServerToolUse(use["id"], name, query, summary, readable[:4000], error is not None)


def search_tool(model: str) -> JSON:
    """Anthropic's web search for `model`, at most MAX_SEARCHES uses per request."""
    version = ("web_search_20260209" if model.startswith(_DYNAMIC_FILTERING)
               else "web_search_20250305")
    return {"type": version, "name": "web_search", "max_uses": MAX_SEARCHES}


def to_tool(spec: ToolSpec) -> JSON:
    return {"name": spec.name, "description": spec.description, "input_schema": spec.parameters}


class Prefix:
    """Fingerprint of what a thinking block is bound to: the system prompt, the tools and
    every turn before it, earlier thinking excepted. The API rejects a block replayed after
    any of them changed, so its fingerprint is kept with it and compared before replaying."""

    def __init__(self, system: str, tools: Sequence[JSON]) -> None:
        definitions = sorted(json.dumps(t, sort_keys=True) for t in tools)
        self._hash = hashlib.sha256(json.dumps([system, definitions]).encode())
        self._turns = 0  # how many of the turns are in _hash

    def of(self, turns: Sequence[JSON]) -> str:
        """The fingerprint of `turns`: what comes next is bound to. Takes a growing list
        whose last turn may still grow (a message of the same role merged into it), so
        that one is hashed anew each time."""
        for turn in turns[self._turns:-1]:
            self._hash.update(_turn_digest(turn))
        self._turns = max(self._turns, len(turns) - 1)
        whole = self._hash.copy()
        if turns:
            whole.update(_turn_digest(turns[-1]))
        return whole.hexdigest()[:16]


def _turn_digest(turn: JSON) -> bytes:
    content = [c for c in turn["content"] if c["type"] not in _THINKING]
    return json.dumps([turn["role"], content], sort_keys=True).encode()


def to_messages(messages: Sequence[Message], model: str, system: str = "",
                tools: Sequence[JSON] = (), *, search: bool = True,
                refused: Collection[str] = ()) -> tuple[list[JSON], str]:
    """Kaden messages to Anthropic turns, and the Prefix the answer's reasoning is bound
    to. Tool results ride in user turns, and adjacent same-role turns are merged with tool
    results first, as the API requires. Reasoning is replayed only to the model that
    produced it and while its Prefix is unchanged. A tool Anthropic
    ran is replayed as it came, to the model that ran it while `search` is on, only after
    the user's latest message: its results hold the pages' text, which every later request
    would pay for again. Earlier ones, and the rest, go as text, and with them goes the
    reasoning that followed in the same answer: it is bound to the blocks as they came,
    which the Prefix of the turns before it does not see. `tools` are the request's tool
    definitions; `refused`, the ids of server tool uses the API would not take back,
    which go as text too."""
    out: list[JSON] = []
    prefix = Prefix(system, tools)
    latest = max((i for i, m in enumerate(messages) if m.role is Role.USER
                  and any(isinstance(b, Text) for b in m.blocks)), default=-1)
    for i, message in enumerate(messages):
        role = "assistant" if message.role is Role.ASSISTANT else "user"
        bound = prefix.of(out) if role == "assistant" else None
        content: list[JSON] = []
        rewritten = False  # a tool Anthropic ran went as text: what it thought after is void
        # Thoughts kept among the server blocks go only while the message still has them
        # as Reasoning: Memory drops all of a message's thinking when it shortens it.
        carried = any(isinstance(b, Reasoning) and (b.state or {}).get("with_server_blocks")
                      for b in message.blocks)
        covered = 0  # text blocks the server blocks just sent hold already
        for b in message.blocks:
            if rewritten and isinstance(b, Reasoning):
                continue
            if covered and isinstance(b, Text) and b.text:
                covered -= 1
                continue
            made = _to_content(b, model, bound, search and i > latest, refused,
                               carried=carried)
            if role == "user" and isinstance(b, (Image, Document)) and b.path:
                made.insert(0, {"type": "text", "text": attached_at(b)})  # where it is
            if isinstance(b, ServerToolUse) and made:
                if made[0]["type"] == "text":
                    rewritten = True
                else:
                    covered = b.state["texts"]
            content += made
        if not content:
            continue
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(content)
        else:
            out.append({"role": role, "content": content})
        if role == "user":  # tool results first, then documents, before the text about them
            out[-1]["content"].sort(key=lambda c: _USER_ORDER.get(c["type"], 2))
    return out, prefix.of(out)


_USER_ORDER = {"tool_result": 0, "document": 1}


def _riding(within: bool) -> JSON:
    """A thought among a turn's server blocks is replayed with them, in their state, and
    is marked so that it is not sent a second time on its own (and so that the replay can
    tell it is still there: to_messages)."""
    return {"with_server_blocks": True} if within else {}


def _to_content(block: Block, model: str, bound: str | None, search: bool,
                refused: Collection[str] = (), *, carried: bool = False) -> list[JSON]:
    match block:
        case Text(text=text):
            return [{"type": "text", "text": text}] if text else []
        case Reasoning(state={"with_server_blocks": True}):
            return []  # replayed among the server blocks, or void with them
        case Reasoning(model=produced_by) if produced_by != model:
            return []  # another model's signature would be rejected
        case Reasoning(state=state) if bound is None or (state or {}).get("prefix") != bound:
            return []  # so would one bound to a different system prompt, tools or history
        case Reasoning(text=text, state={"provider": "anthropic", "signature": signature}):
            return [{"type": "thinking", "thinking": text, "signature": signature}]
        case Reasoning(state={"provider": "anthropic", "redacted": data}):
            return [{"type": "redacted_thinking", "data": data}]
        case Reasoning():
            return []  # unsigned reasoning cannot be replayed
        case ServerToolUse(state={"provider": "anthropic", "model": ran_on, "blocks": raw}) \
                if search and ran_on == model and block.id not in refused and not any(
                    c.get("id") in refused for c in raw if c.get("type") == "server_tool_use"):
            # The turn's server blocks ride on its first shown use, with the thinking
            # between them while what it is bound to is unchanged.
            kept = carried and block.state.get("prefix") == bound
            return [c for c in raw if kept or c.get("type") not in _THINKING]
        case ServerToolUse():
            return [{"type": "text", "text": server_tool_text(block)}]
        case ToolCall(id=id, name=name, arguments=arguments):
            return [{"type": "tool_use", "id": _INVALID_ID_CHARS.sub("_", id), "name": name,
                     "input": arguments}]
        case ToolResult(call_id=call_id, status=status, attachments=attached):
            content: str | list[JSON] = result_text(block)
            if attached:  # what the tool returned to look at, inside its result
                content = [{"type": "text", "text": content},
                           *(c for a in attached
                             for c in _to_content(a, model, bound, search, refused))]
            return [{"type": "tool_result",
                     "tool_use_id": _INVALID_ID_CHARS.sub("_", call_id),
                     "content": content, "is_error": status in ERROR_STATUSES}]
        case OperationResult():
            return [{"type": "text", "text": operation_text(block)}]
        case Image(media_type=media_type, data=data):
            return [{"type": "image",
                     "source": {"type": "base64", "media_type": media_type, "data": data}}]
        case File():
            return [{"type": "text", "text": attachment_text(block)}]
        case Document(data=data):
            return [{"type": "document", "source": {
                "type": "base64", "media_type": "application/pdf", "data": data}}]
    return []  # OpaqueBlock


def _map_error(error: Exception) -> CoreError:
    if isinstance(error, anthropic.APIStatusError):
        body = error.body if isinstance(error.body, dict) else {}
        detail = body.get("error") if isinstance(body.get("error"), dict) else {}
        text = str(detail.get("message", error.message))
        return status_error(error.status_code,
                            f"{error.status_code} {detail.get('type', '')}: {text}",
                            transient=detail.get("type") in _TRANSIENT_ERROR_TYPES,
                            headers=error.response.headers)
    if isinstance(error, (anthropic.APIConnectionError, httpx2.TransportError)):
        return transport_error(error)
    return CoreError(f"{type(error).__name__}: {error}")
