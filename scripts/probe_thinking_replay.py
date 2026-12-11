"""Probe native thinking replay on Bailian with two synthetic requests."""
import argparse
import logging
import os

from anthropic import Anthropic, DefaultHttpxClient

from biodiscovery.core.model import THINKING_BLOCK_TYPES, ModelResponse, exchange_messages


BASE_URL = "https://dashscope.aliyuncs.com/apps/anthropic"
TOOLS = [dict(name="fixture_result", description="Return a fixed synthetic test value.",
              input_schema=dict(type="object", properties={}, additionalProperties=False))]


def probe(client, model):
    messages = [dict(role="user", content="Call fixture_result once, then report the returned value.")]
    request = dict(model=model, max_tokens=4096, tools=TOOLS, tool_choice=dict(type="auto"))
    for round_number in (1, 2):
        try:
            response = ModelResponse.from_message(client.messages.create(**request, messages=messages))
        except Exception as error:
            print(f"round={round_number} failed type={type(error).__name__} "
                  f"http_status={getattr(error, 'status_code', None)}")
            return 1
        if round_number == 2:
            print("round=2 accepted http_status=200")
            return 0
        thinking = [block for block in response.blocks if block["type"] in THINKING_BLOCK_TYPES]
        print(f"round=1 http_status=200 thinking_blocks={len(thinking)} "
              f"nonempty_signatures={sum(bool(block.get('signature')) for block in thinking)}")
        if (not thinking or response.stop_reason != "tool_use" or len(response.calls) != 1
                or response.calls[0]["name"] != "fixture_result"):
            print("probe=inconclusive missing_native_thinking_or_expected_tool_call")
            return 2
        call = response.calls[0]
        reply = dict(type="tool_result", tool_use_id=call["id"], content="42")
        messages.extend(exchange_messages(dict(blocks=response.blocks, replies=[dict(result=reply)])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=["glm-5.4", "kimi-k3.1-pro"])
    args = parser.parse_args()
    key = os.getenv("DASHSCOPE_API_KEY")
    if not key:
        parser.error("Set DASHSCOPE_API_KEY to a key authorized for this Bailian gateway.")
    logging.disable(logging.CRITICAL)
    with Anthropic(base_url=BASE_URL, api_key=key, timeout=90, max_retries=0,
                   http_client=DefaultHttpxClient(follow_redirects=False)) as client:
        return probe(client, args.model)


if __name__ == "__main__":
    raise SystemExit(main())
