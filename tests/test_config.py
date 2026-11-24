from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from _support import ROOT, setUpModule, tearDownModule  # noqa: F401

from webminisearch.config import CLIENT_RESOLVED_SECRETS, SECRET_ENV_VARS, SearchConfig, load_secrets


class ConfigTest(unittest.TestCase):
    """Every test runs in an empty working directory, with an empty project root."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cwd = self.tmp / "cwd"
        self.cwd.mkdir()
        previous = os.getcwd()
        os.chdir(self.cwd)
        self.addCleanup(os.chdir, previous)
        root = patch("webminisearch.config._PROJECT_ROOT", self.tmp / "root")
        root.start()
        self.addCleanup(root.stop)
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for var in SECRET_ENV_VARS.values():
            os.environ.pop(var, None)
        self.no_secrets = self._write("empty_secrets.json", {})

    def _write(self, name: str, data: dict, folder: Path | None = None) -> Path:
        path = (folder or self.tmp) / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_no_files_give_defaults(self) -> None:
        self.assertEqual(SearchConfig.load(), SearchConfig())

    def test_an_explicit_path_must_exist(self) -> None:
        with self.assertRaisesRegex(FileNotFoundError, "Configuration file not found"):
            SearchConfig.load(self.tmp / "typo.json")
        with self.assertRaisesRegex(FileNotFoundError, "Secrets file not found"):
            load_secrets(self.tmp / "typo.json")

    def test_known_keys_loaded_unknown_and_secret_keys_ignored(self) -> None:
        path = self._write("config.json", {"rrf_k": 10, "bogus": 1, "openalex_api_key": "leak"})
        with patch("webminisearch.config.log_warning") as warn:
            config = SearchConfig.load(path, self.no_secrets)
        self.assertEqual(config.rrf_k, 10)
        self.assertIsNone(config.openalex_api_key)
        self.assertIn("bogus", warn.call_args[0][0])
        self.assertIn("openalex_api_key", warn.call_args[0][0])

    def test_renamed_settings_are_unknown_keys(self) -> None:
        path = self._write("config.json", {"region": "it-it", "duckduckgo_region": "uk-en"})
        with patch("webminisearch.config.log_warning") as warn:
            config = SearchConfig.load(path, self.no_secrets)
        self.assertEqual(config.duckduckgo_region, "uk-en")
        self.assertIn("region", warn.call_args[0][0])

    def test_environment_overrides_secrets_file(self) -> None:
        path = self._write("secrets.json", {"semantic_scholar_api_key": "file", "openalex_api_key": " "})
        self.assertEqual(load_secrets(path), {"semantic_scholar_api_key": "file"})
        os.environ["SEMANTIC_SCHOLAR_API_KEY"] = "env"
        config = SearchConfig.load(None, path)
        self.assertEqual(config.semantic_scholar_api_key, "env")

    def test_google_key_is_read_where_the_ai_client_reads_it(self) -> None:
        self.assertEqual(CLIENT_RESOLVED_SECRETS, {"google_api_key"})
        elsewhere = self._write("secrets.json", {"google_api_key": "g", "github_token": "t"})
        self.assertEqual(load_secrets(elsewhere), {"github_token": "t"})  # the client would not find it
        self._write("secrets.json", {"google_api_key": "g"}, folder=self.cwd)
        self.assertEqual(load_secrets(elsewhere), {"google_api_key": "g", "github_token": "t"})
        os.environ["GOOGLE_API_KEY"] = "env"
        self.assertEqual(load_secrets(self.no_secrets), {"google_api_key": "env"})

    def test_template_placeholders_are_ignored(self) -> None:
        shutil.copy(ROOT / "secrets.json.example", self.cwd / "secrets.json")
        with patch("webminisearch.config.log_warning") as warn:
            self.assertEqual(load_secrets(), {})
        self.assertEqual(warn.call_count, len(SECRET_ENV_VARS))

    def test_unreadable_files_name_the_file(self) -> None:
        path = self.tmp / "config.json"
        path.write_text("[1, 2]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "must contain a JSON object"):
            SearchConfig.load(path, self.no_secrets)
        path.write_text("{oops", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "config.json is not valid JSON"):
            SearchConfig.load(path, self.no_secrets)

    def test_validate(self) -> None:
        SearchConfig().validate()
        SearchConfig(stackexchange_site="math.stackexchange").validate()
        for bad in ({"max_results": 0}, {"max_results": 10.5}, {"max_results": "10"}, {"max_results": True},
                    {"rrf_k": -1}, {"timeout": 0}, {"max_workers": 0}, {"max_retries": 11},
                    {"wikimedia_language": "en.evil.com/x"}, {"source_weights": {"a": -1.0}},
                    {"source_weights": {"a": "2"}}, {"source_weights": {"a": 11.0}}, {"source_weights": ["a"]},
                    {"default_sources": "arxiv"}, {"duckduckgo_region": 5},
                    {"duckduckgo_safesearch": "strict"}, {"stackexchange_site": "stackoverflow.com/x?y"},
                    {"stackexchange_site": ""}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                SearchConfig(**bad).validate()

    def test_save_round_trip_leaves_keys_out(self) -> None:
        config = SearchConfig(rrf_k=5, duckduckgo_region="it-it", source_weights={"arxiv": 2.0},
                              semantic_scholar_api_key="secret", openalex_api_key="secret")
        target = config.save(self.tmp / "sub" / "config.json")
        self.assertEqual(target, self.tmp / "sub" / "config.json")
        text = target.read_text(encoding="utf-8")
        self.assertNotIn("secret", text)
        self.assertNotIn("api_key", text)
        reloaded = SearchConfig.load(target, self.no_secrets)
        self.assertEqual(reloaded, SearchConfig(rrf_k=5, duckduckgo_region="it-it", source_weights={"arxiv": 2.0}))

    def test_shipped_config_matches_defaults(self) -> None:
        shipped = SearchConfig.load(ROOT / "config.json.example", self.no_secrets)
        self.assertEqual(shipped, SearchConfig())


if __name__ == "__main__":
    unittest.main()
