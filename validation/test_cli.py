"""Unified commands must preserve their existing arguments and exit status."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from stocksage.__main__ import main


class CommandTests(unittest.TestCase):
    def test_command_help(self):
        for command in ("demo", "experiment", "update-news", "workbench", "research", "graph", "tushare", "collect", "collect-fresh"):
            with self.subTest(command=command), redirect_stdout(StringIO()) as output:
                with self.assertRaises(SystemExit) as result:
                    main([command, "--help"])
                self.assertEqual(result.exception.code, 0)
                self.assertIn("stocksage " + command, output.getvalue())

    def test_workbench_folder_and_port(self):
        with patch("stocksage.workbench.__main__.load_batches") as load, patch("stocksage.workbench.__main__.serve") as serve:
            main(["workbench", "reports", "--database", "links.db", "--port", "8800"])
        load.assert_called_once_with(Path("reports"), Path("links.db"))
        serve.assert_called_once_with(None, port=8800, workbench=load.return_value)

    def test_research_cli_does_not_return_the_result_as_an_exit_code(self):
        with patch("stocksage.research_demo.run_demo", return_value={"status": "passed"}) as run:
            with redirect_stdout(StringIO()):
                self.assertIsNone(main(["research", "demo", "--output", "reports"]))
        run.assert_called_once_with(Path("reports"))
