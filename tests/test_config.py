from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from _support import setUpModule, tearDownModule  # noqa: F401

from webminisearch.config import SECRET_ENV_VARS, SearchConfig, load_secrets


class ConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for var in SECRET_ENV_VARS.values():
            os.environ.pop(var, None)

    def _write(self, name: str, data: dict) -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_missing_files_give_defaults(self) -> None:
        config = SearchConfig.load(self.tmp / "none.json", self.tmp / "none.json")
        self.assertEqual(config, SearchConfig())

    def test_known_keys_loaded_unknown_and_secret_keys_ignored(self) -> None:
        path = self._write("config.json", {"rrf_k": 10, "bogus": 1, "openalex_api_key": "leak"})
        with patch("webminisearch.config.log_warning") as warn:
            config = SearchConfig.load(path, self.tmp / "none.json")
        self.assertEqual(config.rrf_k, 10)
        self.assertIsNone(config.openalex_api_key)
        self.assertIn("bogus", warn.call_args[0][0])
        self.assertIn("openalex_api_key", warn.call_args[0][0])

    def test_environment_overrides_secrets_file(self) -> None:
        path = self._write("secrets.json", {"semantic_scholar_api_key": "file", "openalex_api_key": " "})
        self.assertEqual(load_secrets(path), {"semantic_scholar_api_key": "file"})
        os.environ["SEMANTIC_SCHOLAR_API_KEY"] = "env"
        config = SearchConfig.load(self.tmp / "none.json", path)
        self.assertEqual(config.semantic_scholar_api_key, "env")

    def test_template_placeholders_are_ignored(self) -> None:
        example = Path(__file__).resolve().parent.parent / "secrets.json.example"
        with patch("webminisearch.config.log_warning") as warn:
            self.assertEqual(load_secrets(example), {})
        self.assertEqual(warn.call_count, len(SECRET_ENV_VARS))

    def test_non_object_file_is_an_error(self) -> None:
        path = self.tmp / "config.json"
        path.write_text("[1, 2]", encoding="utf-8")
        with self.assertRaises(ValueError):
            SearchConfig.load(path, self.tmp / "none.json")

    def test_validate(self) -> None:
        SearchConfig().validate()
        SearchConfig(stackexchange_site="math.stackexchange").validate()
        for bad in ({"max_results": 0}, {"rrf_k": -1}, {"timeout": 0}, {"max_workers": 0},
                    {"wikipedia_language": "en.evil.com/x"}, {"source_weights": {"a": -1.0}},
                    {"safesearch": "strict"}, {"stackexchange_site": "stackoverflow.com/x?y"},
                    {"stackexchange_site": ""}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                SearchConfig(**bad).validate()

    def test_save_round_trip_leaves_keys_out(self) -> None:
        config = SearchConfig(rrf_k=5, region="it-it", source_weights={"arxiv": 2.0},
                              semantic_scholar_api_key="secret", openalex_api_key="secret")
        target = config.save(self.tmp / "sub" / "config.json")
        self.assertEqual(target, self.tmp / "sub" / "config.json")
        text = target.read_text(encoding="utf-8")
        self.assertNotIn("secret", text)
        self.assertNotIn("api_key", text)
        reloaded = SearchConfig.load(target, self.tmp / "none.json")
        self.assertEqual(reloaded, SearchConfig(rrf_k=5, region="it-it", source_weights={"arxiv": 2.0}))

    def test_shipped_config_matches_defaults(self) -> None:
        root = Path(__file__).resolve().parent.parent
        shipped = SearchConfig.load(root / "config.json.example", self.tmp / "none.json")
        self.assertEqual(shipped, SearchConfig())


if __name__ == "__main__":
    unittest.main()
