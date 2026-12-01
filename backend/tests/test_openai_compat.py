from types import SimpleNamespace as NS

from agentos.llm.base import LLMRequest, Message, ToolCall, ToolResultBlock, ToolSpec
from agentos.llm.openai_compat import (
    OpenAICompatProvider,
    from_openai_response,
    to_openai_messages,
)


def fake_response(content="", tool_calls=None, finish="stop", model="some/model"):
    msg = NS(content=content, tool_calls=tool_calls)
    return NS(
        model=model,
        choices=[NS(message=msg, finish_reason=finish)],
        usage=NS(prompt_tokens=11, completion_tokens=7),
    )


def tc(id, name, args):
    return NS(id=id, function=NS(name=name, arguments=args))


def test_translates_conversation_with_tool_round_trip():
    msgs = [
        Message(role="user", text="read it"),
        Message(role="assistant", text="", tool_calls=[ToolCall(id="c1", name="fs__read", arguments={"p": "a"})]),
        Message(role="user", tool_results=[ToolResultBlock(tool_call_id="c1", content="hello")]),
    ]
    out = to_openai_messages("be brief", msgs)
    assert out[0] == {"role": "system", "content": "be brief"}
    assert out[1] == {"role": "user", "content": "read it"}
    assert out[2]["tool_calls"][0]["function"] == {"name": "fs__read", "arguments": '{"p": "a"}'}
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": "hello"}


def test_parses_text_tool_calls_and_usage():
    r = from_openai_response(fake_response("hi", [tc("c1", "t", '{"a": 1}')], "tool_calls"), "req")
    assert r.text == "hi" and r.tool_calls[0].arguments == {"a": 1}
    assert r.stop_reason == "tool_use"
    assert (r.usage.input_tokens, r.usage.output_tokens) == (11, 7)
    assert r.model == "some/model"


def test_malformed_tool_arguments_do_not_crash():
    r = from_openai_response(fake_response("", [tc("c1", "t", "{not json")]), "req")
    assert "_parse_error" in r.tool_calls[0].arguments


def test_non_object_arguments_are_flagged():
    r = from_openai_response(fake_response("", [tc("c1", "t", "[1,2]")]), "req")
    assert "_parse_error" in r.tool_calls[0].arguments


async def test_provider_sends_tools_and_returns_response():
    sent = {}

    async def create(**kw):
        sent.update(kw)
        return fake_response("done")

    client = NS(chat=NS(completions=NS(create=create)))
    p = OpenAICompatProvider(client=client)
    req = LLMRequest(
        model="openrouter/free",
        system="s",
        messages=[Message(role="user", text="hi")],
        tools=[ToolSpec(name="t", description="d", input_schema={"type": "object"})],
    )
    resp = await p.complete(req)
    assert resp.text == "done"
    assert sent["model"] == "openrouter/free"
    assert sent["tools"][0]["function"]["name"] == "t"
