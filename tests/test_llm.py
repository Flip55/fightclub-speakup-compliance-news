import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import llm
from app.config import settings


class LLMClientTest(unittest.TestCase):
    def setUp(self):
        self.originals = {
            "anthropic_api_key": settings.anthropic_api_key,
            "anthropic_managed_api_key": settings.anthropic_managed_api_key,
            "anthropic_managed_base_url": settings.anthropic_managed_base_url,
            "anthropic_model": settings.anthropic_model,
        }

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(settings, name, value)

    def test_managed_credentials_take_priority_and_use_sdk(self):
        settings.anthropic_managed_api_key = "managed-key"
        settings.anthropic_managed_base_url = "https://managed.example"
        settings.anthropic_model = "claude-test"
        create = Mock(return_value=SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="first"),
                SimpleNamespace(type="tool_use"),
                SimpleNamespace(type="text", text="second"),
            ]
        ))
        client = SimpleNamespace(messages=SimpleNamespace(create=create))

        with patch("app.llm.Anthropic", return_value=client) as factory:
            result = llm.complete("prompt", 123)

        factory.assert_called_once_with(api_key="managed-key", base_url="https://managed.example", timeout=120)
        self.assertEqual(result, "firstsecond")
        create.assert_called_once_with(
            model="claude-test",
            max_tokens=123,
            messages=[{"role": "user", "content": "prompt"}],
            extra_body={"temperature": 0.2},
        )

    def test_personal_key_used_without_managed_credentials(self):
        settings.anthropic_managed_api_key = ""
        settings.anthropic_managed_base_url = ""
        settings.anthropic_api_key = "direct-key"
        with patch("app.llm.Anthropic", return_value="client") as factory:
            self.assertEqual(llm._client(), "client")
        factory.assert_called_once_with(api_key="direct-key", timeout=120)

    def test_partial_managed_credentials_fall_back_to_personal_key(self):
        settings.anthropic_managed_api_key = "managed-key"
        settings.anthropic_managed_base_url = ""
        settings.anthropic_api_key = "direct-key"
        with patch("app.llm.Anthropic", return_value="client") as factory:
            llm._client()
        factory.assert_called_once_with(api_key="direct-key", timeout=120)

    def test_missing_credentials_fail_explicitly(self):
        settings.anthropic_managed_api_key = ""
        settings.anthropic_managed_base_url = ""
        settings.anthropic_api_key = ""
        with patch("app.llm.Anthropic", return_value="client"), \
             self.assertRaisesRegex(RuntimeError, "No Claude credentials"):
            llm._client()


if __name__ == "__main__":
    unittest.main()
