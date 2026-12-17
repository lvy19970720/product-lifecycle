"""Load observations and files produced by isolated acceptance runs."""

import hashlib
import json
import unittest
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent / ".evidence"


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


class AcceptanceCase(unittest.TestCase):
    def evidence(self, number):
        path = EVIDENCE / f"ac{number:02}.json"
        self.assertTrue(
            path.is_file(), f"Missing observed evidence for AC-{number}: {path}"
        )
        observed = json.loads(path.read_text(encoding="utf-8"))
        self.assertIsInstance(observed, dict, f"Malformed evidence for AC-{number}")
        return observed

    def artifacts(self, number):
        path = EVIDENCE / f"ac{number:02}"
        self.assertTrue(path.is_dir(), f"Missing run artifacts for AC-{number}: {path}")
        return path
