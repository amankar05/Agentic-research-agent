"""Tests for LLM JSON parsing/repair, config loading, and CLI parsing."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from agent_cli.cli import build_parser, main
from agent_cli.config import DEFAULT_GOAL, ConfigError, build_config, load_dotenv
from agent_cli.llm import (
    AnthropicClient,
    GeminiClient,
    LLMClient,
    LLMError,
    LLMResponseFormatError,
    OpenAICompatibleClient,
    complete_json,
    extract_json_object,
)


class SequenceLLMClient(LLMClient):
    """Test double returning predetermined responses."""

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def complete(self, *, system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
                "json_mode": json_mode,
            }
        )
        return self._responses.pop(0)


class LLMParsingAndConfigTests(unittest.TestCase):
    def test_extract_json_strips_markdown_fence(self) -> None:
        raw = "Here is the plan:\n```json\n{\"reasoning\": \"ok\", \"steps\": []}\n```"
        parsed = extract_json_object(raw)
        self.assertEqual(parsed["reasoning"], "ok")
        self.assertEqual(parsed["steps"], [])

    def test_complete_json_repairs_invalid_output_once(self) -> None:
        client = SequenceLLMClient(
            [
                "not valid json at all",
                '{"reasoning": "fixed", "steps": [{"step_id": 1}]}',
            ]
        )
        obj = complete_json(
            client,
            system_prompt="sys",
            user_prompt="user",
            required_keys=("reasoning", "steps"),
        )
        self.assertEqual(obj["reasoning"], "fixed")
        self.assertEqual(len(client.calls), 2)

    def test_complete_json_raises_after_failed_repair(self) -> None:
        client = SequenceLLMClient(["bad", "still bad"])
        with self.assertRaises(LLMResponseFormatError):
            complete_json(
                client,
                system_prompt="sys",
                user_prompt="user",
                required_keys=("reasoning",),
            )

    def test_build_config_requires_llm_key(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with patch("agent_cli.config.load_dotenv"):
                with self.assertRaises(ConfigError):
                    build_config()

    def test_build_config_auto_detects_gemini_and_defaults_goal(self) -> None:
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-gem-key"}, clear=True):
            with patch("agent_cli.config.load_dotenv"):
                cfg = build_config(simulate_failure=True)
        self.assertEqual(cfg.goal, DEFAULT_GOAL)
        self.assertEqual(cfg.llm_provider, "gemini")
        self.assertTrue(cfg.simulate_failure)

    def test_load_dotenv_reads_file_without_overriding_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text('OPENAI_API_KEY="from_file"\nTAVILY_API_KEY=from_file\n', encoding="utf-8")
            with patch.dict(os.environ, {"OPENAI_API_KEY": "already_set"}, clear=True):
                load_dotenv(env_file)
                self.assertEqual(os.environ["OPENAI_API_KEY"], "already_set")
                self.assertEqual(os.environ["TAVILY_API_KEY"], "from_file")

    def test_cli_parser_accepts_goal_and_simulate_failure(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["--goal", "Custom goal", "--simulate-failure", "--failure-mode", "timeout"])
        self.assertEqual(args.goal_flag, "Custom goal")
        self.assertTrue(args.simulate_failure)
        self.assertEqual(args.failure_mode, "timeout")

    def test_cli_returns_exit_code_2_when_llm_key_missing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with patch("agent_cli.config.load_dotenv"):
                code = main(["--goal", "Test"])
        self.assertEqual(code, 2)

    def test_build_config_auto_detects_anthropic(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=True):
            with patch("agent_cli.config.load_dotenv"):
                cfg = build_config()
        self.assertEqual(cfg.llm_provider, "anthropic")
        self.assertIn("claude", cfg.llm_model)

    def test_openai_client_retries_transient_503_then_succeeds(self) -> None:
        session = MagicMock(spec=requests.Session)
        fail_resp = MagicMock()
        fail_resp.status_code = 503
        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.raise_for_status.return_value = None
        ok_resp.json.return_value = {"choices": [{"message": {"content": '{"ok": true}'}}]}
        session.post.side_effect = [fail_resp, ok_resp]

        client = OpenAICompatibleClient(
            api_key="k",
            model="gpt-4o-mini",
            session=session,
            sleep_fn=lambda _: None,
        )
        out = client.complete(system_prompt="s", user_prompt="u", json_mode=True)
        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(session.post.call_count, 2)

    def test_gemini_and_anthropic_clients_parse_responses(self) -> None:
        gem_session = MagicMock(spec=requests.Session)
        gem_resp = MagicMock()
        gem_resp.status_code = 200
        gem_resp.raise_for_status.return_value = None
        gem_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "gemini-ok"}]}}]
        }
        gem_session.post.return_value = gem_resp
        gem = GeminiClient(api_key="gk", model="gemini-2.5-flash", session=gem_session)
        self.assertEqual(gem.complete(system_prompt="s", user_prompt="u"), "gemini-ok")

        ant_session = MagicMock(spec=requests.Session)
        ant_resp = MagicMock()
        ant_resp.status_code = 200
        ant_resp.raise_for_status.return_value = None
        ant_resp.json.return_value = {
            "content": [{"type": "text", "text": "anthropic-ok"}]
        }
        ant_session.post.return_value = ant_resp
        ant = AnthropicClient(api_key="ak", model="claude-3-5-haiku-latest", session=ant_session)
        self.assertEqual(ant.complete(system_prompt="s", user_prompt="u"), "anthropic-ok")

    def test_openai_client_raises_on_malformed_response_shape(self) -> None:
        session = MagicMock(spec=requests.Session)
        bad_resp = MagicMock()
        bad_resp.status_code = 200
        bad_resp.raise_for_status.return_value = None
        bad_resp.json.return_value = {"unexpected": []}
        session.post.return_value = bad_resp

        client = OpenAICompatibleClient(api_key="k", model="m", session=session)
        with self.assertRaises(LLMError):
            client.complete(system_prompt="s", user_prompt="u")


if __name__ == "__main__":
    unittest.main()
