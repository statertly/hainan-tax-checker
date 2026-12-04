import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from openpyxl import load_workbook

from app import pipeline


class UploadedPdfTest(unittest.TestCase):
    archive = next(pipeline.ARCHIVE_DIR.glob("A-*.pdf"))

    def test_scan_is_skipped_without_renumbering_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scan_path = root / "scan.pdf"
            with pymupdf.open() as pdf:
                pdf.new_page()
                pdf.save(scan_path)

            with patch.object(pipeline, "ARTIFACT_DIR", root / "reports"):
                events = list(pipeline.iter_run(
                    [str(scan_path), str(self.archive)],
                    {"upload_id": "a1b2c3d4e5", "file_names": ["scan.pdf", "=1+1.pdf"]},
                    "r-upload-test",
                ))
            results = events[-1][1]["results"]
            self.assertEqual([(r["company_id"], r["name"]) for r in results], [("B", "=1+1")])
            self.assertEqual(
                results[0]["checks"][0]["evidence_refs"][0]["doc_id"], "up-a1b2c3d4e5-2"
            )
            self.assertTrue(any("OCR" in data["message"] for event, data in events if event == "notice"))
            xlsx = next(data["path"] for event, data in events if event == "artifact" and data["kind"] == "xlsx")
            workbook = load_workbook(xlsx)
            try:
                self.assertEqual(workbook.worksheets[0]["A2"].value, "=1+1")
                self.assertEqual(workbook.worksheets[0]["A2"].data_type, "s")
            finally:
                workbook.close()

    def test_empty_upload_does_not_use_demo_or_request_paths(self):
        events = list(pipeline.iter_run(
            None, {"upload_id": "a1b2c3d4e5", "doc_paths": [str(self.archive)]},
            "r-upload-empty-test",
        ))
        self.assertEqual(events[-1][1]["results"], [])
        self.assertFalse(any(event == "artifact" for event, _ in events))
