"""Exercise the Telegram response path through the real SDK, without network IO."""

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from openai import AsyncOpenAI, BadRequestError, DefaultAsyncHttpxClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from response_config import load_response_config  # noqa: E402

# OpenAI 2.x uses httpx; 3.x uses httpx2. Keep coverage valid at the declared
# minimum SDK version as well as the latest release installed by requirements.txt.
try:
    import httpx2
except ImportError:
    sdk_http = httpx
else:
    sdk_http = httpx2 if issubclass(DefaultAsyncHttpxClient, httpx2.AsyncClient) else httpx


class ResponsesIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # Imports must not load deployment secrets, create chat files, or initialize
        # an unmocked application client. Requests below use a separate real SDK.
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}, clear=True),
            patch("dotenv.load_dotenv", return_value=False),
            patch("chat_manager.ChatManager"),
            patch("openai.AsyncOpenAI"),
        ):
            cls.handlers = importlib.import_module("handlers")
            cls.conversations = importlib.import_module("conversation_manager")
            with patch("utils.setup_logging"):
                cls.bot = importlib.import_module("bot")

    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "openai_request.json"
        self.config = {
            "model": "gpt-4.1-mini",
            "instructions": 'Сохраняй инструкции. Пример JSON: {"result": "ok"}.',
            "input": [
                {"role": "user", "content": "Пример"},
                {"role": "assistant", "content": "Образец ответа"},
            ],
            "tools": [{"type": "file_search", "vector_store_ids": ["vs_existing"]}],
            "tool_choice": "auto",
            "parallel_tool_calls": False,
            "text": {"format": {"type": "text"}},
            "max_output_tokens": 512,
        }
        self.path.write_text(json.dumps(self.config, ensure_ascii=False), encoding="utf-8")
        self.requests = []
        self.fail_next = False
        self.client = AsyncOpenAI(
            api_key="test-key",
            base_url="https://openai.invalid/v1",
            max_retries=0,
            http_client=DefaultAsyncHttpxClient(transport=sdk_http.MockTransport(self.respond)),
        )
        self.addAsyncCleanup(self.client.close)
        for target, attribute, value in (
            (self.handlers, "client", self.client),
            (self.handlers, "OPENAI_REQUEST_CONFIG_FILE", str(self.path)),
            (self.bot, "OPENAI_REQUEST_CONFIG_FILE", str(self.path)),
        ):
            patcher = patch.object(target, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        load_response_config.cache_clear()
        self.addCleanup(load_response_config.cache_clear)
        self.conversations.clear_all_conversations()
        self.addCleanup(self.conversations.clear_all_conversations)

    def respond(self, request):
        self.assertEqual(request.url.path, "/v1/responses")
        self.requests.append(json.loads(request.content))
        if self.fail_next:
            self.fail_next = False
            return sdk_http.Response(
                400,
                json={"error": {"message": "test error", "type": "invalid_request_error"}},
            )
        return sdk_http.Response(
            200,
            json={
                "id": f"resp_{len(self.requests)}",
                "object": "response",
                "created_at": 1,
                "status": "completed",
                "model": self.config["model"],
                "output": [
                    {
                        "type": "message",
                        "id": "msg_test",
                        "role": "assistant",
                        "status": "completed",
                        "content": [{"type": "output_text", "text": "Ответ", "annotations": []}],
                    }
                ],
            },
        )

    async def test_first_and_followup_requests_keep_instructions_and_file_search(self):
        first = await self.handlers.process_with_responses(10, 20, "Первый вопрос")
        second = await self.handlers.process_with_responses(10, 20, "А что дальше?")
        self.assertEqual(first.output_text, "Ответ")
        self.assertEqual(second.id, "resp_2")
        self.assertEqual(len(self.requests), 2)
        for request in self.requests:
            for key, expected in self.config.items():
                if key != "input":
                    self.assertEqual(request[key], expected, key)
            self.assertIs(request["store"], True)
            self.assertNotIn("prompt", request)
            self.assertNotIn("conversation", request)
        self.assertNotIn("previous_response_id", self.requests[0])
        self.assertEqual(
            self.requests[0]["input"],
            self.config["input"] + [{"role": "user", "content": "Первый вопрос"}],
        )
        self.assertEqual(self.requests[1]["previous_response_id"], "resp_1")
        self.assertEqual(self.requests[1]["input"], [{"role": "user", "content": "А что дальше?"}])
        self.assertEqual(self.conversations.get_previous_response_id(10, 20), "resp_2")

    async def test_histories_remain_isolated_and_reset_starts_a_new_chain(self):
        await self.handlers.process_with_responses(10, 20, "Первый")
        await self.handlers.process_with_responses(10, 21, "Другой пользователь")
        await self.handlers.process_with_responses(11, 20, "Другой чат")
        for request in self.requests:
            self.assertNotIn("previous_response_id", request)
        self.conversations.delete_user_conversation(10, 20)
        await self.handlers.process_with_responses(10, 20, "После сброса")
        self.assertNotIn("previous_response_id", self.requests[-1])
        self.assertEqual(self.requests[-1]["input"][:-1], self.config["input"])

    async def test_api_failure_does_not_create_or_advance_history(self):
        self.fail_next = True
        with self.assertRaises(BadRequestError):
            await self.handlers.process_with_responses(10, 20, "Ошибка первого запроса")
        self.assertIsNone(self.conversations.get_previous_response_id(10, 20))
        success = await self.handlers.process_with_responses(10, 20, "Успех")
        self.fail_next = True
        with self.assertRaises(BadRequestError):
            await self.handlers.process_with_responses(10, 20, "Ошибка продолжения")
        self.assertEqual(self.conversations.get_previous_response_id(10, 20), success.id)
        await self.handlers.process_with_responses(10, 20, "Повтор")
        self.assertEqual(self.requests[-1]["previous_response_id"], success.id)
        self.assertEqual(len(self.requests), 4)

    async def test_invalid_configuration_stops_before_lock_or_telegram_startup(self):
        self.path.write_text("{}", encoding="utf-8")
        with (
            patch.object(self.bot, "acquire_lock") as acquire_lock,
            patch.object(self.bot, "ApplicationBuilder") as application_builder,
        ):
            with self.assertRaises(ValueError):
                self.bot.main()
        acquire_lock.assert_not_called()
        application_builder.assert_not_called()
        self.assertEqual(self.requests, [])


if __name__ == "__main__":
    unittest.main()
