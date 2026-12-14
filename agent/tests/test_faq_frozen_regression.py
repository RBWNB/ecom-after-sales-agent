"""Offline source/candidate compatibility for the 50 used regression cases.

This checks source identity and quoting, not Qwen semantic accuracy or new
retrieval quality. Frozen distances/labels are never recalculated here.
"""
import json
from pathlib import Path
import unittest

from after_sales_agent.rag.evidence import EvidenceCandidate, EvidenceDecision, EvidenceQuote, validate_evidence_decision
from after_sales_agent.faq_index import read_approved_demo_faqs


class FrozenFAQRegressionTests(unittest.TestCase):
    """核对已使用50题的来源ID、版本和原文兼容性，不重新评测模型语义效果。"""
    def test_fifty_frozen_candidate_sets_still_resolve_to_exact_source_versions(self):
        root = Path(__file__).resolve().parents[2]
        baseline = json.loads((root / "outputs/FAQ-RAG检索基线-v1.json").read_text())
        sources = {item["id"]: item["metadata"] for item in read_approved_demo_faqs()}
        self.assertEqual(len(baseline["rows"]), 50)
        for row in baseline["rows"]:
            with self.subTest(case=row["id"]):
                candidates = []
                for item in row["top3"]:
                    identifier = item["faq_id"]
                    self.assertIn(identifier, sources)
                    source = sources[identifier]
                    self.assertEqual(source["version"], "demo-policy-v0.1")
                    candidate = EvidenceCandidate(doc_id=identifier, title=source["title"],
                        version=source["version"], source=source["source_location"],
                        text=source["source_text"], distance=float(item["distance"]))
                    candidates.append(candidate)
                self.assertEqual(len(candidates), 3)
                for candidate in candidates:
                    decision = EvidenceDecision(status="supported", evidence=[
                        EvidenceQuote(doc_id=candidate.doc_id, quote=candidate.text)])
                    self.assertEqual(validate_evidence_decision(decision, candidates), [])
                    wrong = decision.model_copy(update={"evidence": [EvidenceQuote(doc_id=candidate.doc_id, quote="不存在的原文引文") ]})
                    self.assertIn("evidence_quote_not_exact_source_substring", validate_evidence_decision(wrong, candidates))
