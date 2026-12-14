"""Text-only adapter for an approved HTTPS Chat Completions endpoint."""
import argparse
import json
import os
import sys
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward a bearer token or project data to another URL.
        return None


def complete(url, model, prompt, key, timeout, opener=None):
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or not model.strip() or timeout <= 0):
        raise ValueError("use an HTTPS endpoint, model name and positive timeout")
    if not key or not prompt.strip():
        raise ValueError("missing key or prompt")
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}],
               "stream": False}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    client = opener or urllib.request.build_opener(NoRedirect)
    with client.open(req, timeout=timeout) as response:
        wire = response.read(4_000_001)
    if len(wire) > 4_000_000:
        raise ValueError("response too large")
    choice = json.loads(wire)["choices"][0]
    message = choice["message"]
    if choice["finish_reason"] != "stop" or message.get("tool_calls") or message.get("function_call"):
        raise ValueError("expected a complete text answer")
    answer = json.loads(message["content"])
    if not isinstance(answer, dict):
        raise ValueError("expected a JSON object")
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="full HTTPS chat completions URL")
    parser.add_argument("--model", required=True)
    parser.add_argument("--key-env", default="MAINTAINER_API_KEY", help="name of the key variable")
    parser.add_argument("--timeout", default=90, type=int)
    args = parser.parse_args()
    try:
        result = complete(args.url, args.model, sys.stdin.buffer.read().decode("utf-8"),
                          os.environ.get(args.key_env), args.timeout)
    except (ValueError, KeyError, IndexError, OSError, TypeError, AttributeError) as exc:
        # A server error or malformed response may include sensitive text.
        sys.exit("Chat adapter failed (" + type(exc).__name__ + ")")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
