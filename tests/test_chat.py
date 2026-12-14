import io
import json
import unittest
from unittest.mock import Mock

from kit import chat


class ChatAdapter(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.url = "https://api.example.invalid/chat/completions"
        self.args = [self.url, "example", "public report", "test-key", 12, self.client]

    def respond(self, text, finish="stop", **extra):
        choice = dict(finish_reason=finish, message=dict(content=text, **extra))
        self.client.open.return_value = io.BytesIO(json.dumps(dict(choices=[choice])).encode())
        return chat.complete(*self.args)

    def test_text_only(self):
        answer = dict(kind="feature", reason="requested enhancement")
        self.assertEqual(self.respond(json.dumps(answer)), answer)
        req = self.client.open.call_args.args[0]
        self.assertEqual(req.full_url, self.url)
        self.assertEqual(req.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(json.loads(req.data), dict(model="example", stream=False,
                         messages=[dict(role="user", content="public report")]))
        self.assertEqual(self.client.open.call_args.kwargs["timeout"], 12)

    def test_rejects_invalid_or_partial_answers(self):
        for invalid in ["[]", "prose", "```json\n{}\n```"]:
            with self.assertRaises(ValueError):
                self.respond(invalid)
        with self.assertRaises(ValueError):
            self.respond("{}", finish="length")
        with self.assertRaises(ValueError):
            self.respond("{}", tool_calls=[{}])

    def test_no_key_or_bad_endpoint_stops_before_request(self):
        for url in ["http://example.invalid", "https://user@example.invalid", self.url+"?key=value"]:
            with self.assertRaises(ValueError):
                chat.complete(url, *self.args[1:])
        self.args[3] = None
        with self.assertRaises(ValueError):
            chat.complete(*self.args)
        self.client.open.assert_not_called()
        self.assertIsNone(chat.NoRedirect().redirect_request(None, None, 302, "", {}, self.url))
