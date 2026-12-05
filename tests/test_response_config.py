"""Regression coverage for replacing managed prompts with local configuration."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from response_config import build_response_params, load_response_config  # noqa: E402


class ResponseConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "openai_request.json"
        load_response_config.cache_clear()
        self.addCleanup(load_response_config.cache_clear)

    def write_config(self, value):
        self.path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return self.path

    @staticmethod
    def valid_config():
        return {
            "model": "gpt-4.1-mini",
            "instructions": 'Отвечай по базе знаний. JSON-пример: {"status": "ok"}.',
        }

    def test_loads_unicode_instructions_without_interpolating_braces(self):
        expected = self.valid_config()
        loaded = load_response_config(self.write_config(expected))
        self.assertEqual(loaded["instructions"], expected["instructions"])
        params = build_response_params(loaded, "Что значит {{status}}?")
        self.assertEqual(params["instructions"], expected["instructions"])
        self.assertEqual(params["input"], [{"role": "user", "content": "Что значит {{status}}?"}])
        self.assertTrue(params["store"])
        self.assertNotIn("prompt", params)
        self.assertNotIn("previous_response_id", params)

    def test_requires_explicit_model_and_instructions(self):
        for field in ("model", "instructions"):
            for value in (None, "", " \n\t", False, 123, [], {}):
                with self.subTest(field=field, value=value):
                    config = self.valid_config()
                    config[field] = value
                    self.write_config(config)
                    load_response_config.cache_clear()
                    with self.assertRaises(ValueError):
                        load_response_config(self.path)
            with self.subTest(missing=field):
                config = self.valid_config()
                del config[field]
                self.write_config(config)
                load_response_config.cache_clear()
                with self.assertRaises(ValueError):
                    load_response_config(self.path)

    def test_rejects_missing_unreadable_or_invalid_json_configuration(self):
        with self.assertRaises(ValueError):
            load_response_config(self.path)
        with self.assertRaises(ValueError):
            load_response_config(Path(self.directory.name))
        for content in ('{"model":', "[]", "null", '"not an object"'):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_response_config(self.path)
        self.path.write_bytes(b"\xff\xfe")
        with self.assertRaises(ValueError):
            load_response_config(self.path)

    def test_rejects_managed_prompt_history_and_sdk_override_fields(self):
        forbidden = {
            "prompt": {"id": "pmpt_old"},
            "previous_response_id": "resp_other_user",
            "conversation": "conv_shared",
            "extra_body": {"prompt": {"id": "pmpt_hidden"}},
            "extra_headers": {"Authorization": "override"},
            "extra_query": {"debug": True},
        }
        for key, value in forbidden.items():
            with self.subTest(key=key):
                config = self.valid_config() | {key: value}
                self.write_config(config)
                load_response_config.cache_clear()
                with self.assertRaises(ValueError):
                    load_response_config(self.path)

    def test_rejects_incompatible_execution_modes(self):
        for key, value in (("stream", True), ("background", True), ("store", False)):
            with self.subTest(key=key):
                self.write_config(self.valid_config() | {key: value})
                load_response_config.cache_clear()
                with self.assertRaises(ValueError):
                    load_response_config(self.path)

    def test_accepts_explicit_synchronous_stored_responses(self):
        config = self.valid_config() | {"stream": False, "background": False, "store": True}
        params = build_response_params(load_response_config(self.write_config(config)), "Привет")
        self.assertIs(params.get("stream", False), False)
        self.assertIs(params.get("background", False), False)
        self.assertIs(params["store"], True)

    def test_preserves_tool_configuration_and_options_on_every_turn(self):
        options = {
            "tools": [{"type": "file_search", "vector_store_ids": ["vs_existing"]}],
            "tool_choice": "auto",
            "parallel_tool_calls": False,
            "reasoning": {"effort": "low"},
            "text": {"format": {"type": "text"}},
            "temperature": 0.3,
            "top_p": 0.9,
            "max_output_tokens": 512,
            "include": ["file_search_call.results"],
            "metadata": {"prompt_version": "existing-production-version"},
        }
        config = load_response_config(self.write_config(self.valid_config() | options))
        before = copy.deepcopy(config)
        first = build_response_params(config, "Первый вопрос")
        second = build_response_params(config, "Продолжение", "resp_123")
        for request in (first, second):
            for key, expected in options.items():
                self.assertEqual(request[key], expected, key)
            self.assertEqual(request["instructions"], config["instructions"])
            self.assertNotIn("prompt", request)
        self.assertEqual(second["previous_response_id"], "resp_123")
        first["tools"][0]["vector_store_ids"].append("vs_mutated")
        self.assertEqual(config, before)
        self.assertEqual(second["tools"], options["tools"])

    def test_static_messages_are_only_sent_at_the_start_of_each_chain(self):
        seed = [
            {"role": "user", "content": "Пример вопроса"},
            {"role": "assistant", "content": "Пример ответа"},
        ]
        config = load_response_config(self.write_config(self.valid_config() | {"input": seed}))
        first = build_response_params(config, "Первый вопрос")
        second = build_response_params(config, "Второй вопрос", "resp_123")
        reset = build_response_params(config, "После сброса")
        self.assertEqual(first["input"], seed + [{"role": "user", "content": "Первый вопрос"}])
        self.assertEqual(second["input"], [{"role": "user", "content": "Второй вопрос"}])
        self.assertEqual(reset["input"], seed + [{"role": "user", "content": "После сброса"}])
        self.assertEqual(config["input"], seed)


if __name__ == "__main__":
    unittest.main()
