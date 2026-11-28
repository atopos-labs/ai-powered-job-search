#!/usr/bin/env python3
"""Regression tests for the 5-stage progress state machine (backend/main.py).

Locks the fix for the stuck-at-100% bug: Stage-1 FINALIZE lines must never
seal the agent stage complete, Stage-2 launch must open it, COMBINED_RERANK
must close it, and 0-total stages must carry a "skipped" note.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from main import (  # noqa: E402
    _apply_progress_line,
    _new_progress,
    _note_agent_activity,
    _progress_snapshot,
)


class ProgressStageTests(unittest.TestCase):
    def test_finalize_lines_never_seal_agent(self) -> None:
        prog = _new_progress()
        _apply_progress_line(prog, "[PROGRESS] FINALIZE 100% (3/3)")
        self.assertEqual("complete", prog["stages"]["finalize"]["status"])
        self.assertNotEqual("complete", prog["stages"]["agent"]["status"])

    def test_stage2_launch_opens_agent(self) -> None:
        prog = _new_progress()
        _apply_progress_line(prog, "[PROGRESS] FINALIZE 100% (3/3)")
        _apply_progress_line(prog, "✅ [STAGE 1 COMPLETE] Baseline jobs extracted (Exit 0). Launching Stage 2: Dynamic Jev Browser MCP Discovery...")
        self.assertEqual("running", prog["stages"]["agent"]["status"])

    def test_agent_activity_counts_and_rerank_closes(self) -> None:
        prog = _new_progress()
        _apply_progress_line(prog, "✨ [AGY_SESSION] Active Conversation ID: abc")
        _note_agent_activity(prog)
        _note_agent_activity(prog)
        self.assertEqual("running", prog["stages"]["agent"]["status"])
        self.assertEqual(2, prog["stages"]["agent"]["done"])
        _apply_progress_line(prog, "📊 [COMBINED_RERANK] Merged and reranked all 60 discovered jobs.")
        self.assertEqual("complete", prog["stages"]["agent"]["status"])

    def test_zero_total_stage_carries_skipped_note(self) -> None:
        prog = _new_progress()
        _apply_progress_line(prog, "[PLAN] AUDIT total=0")
        _apply_progress_line(prog, "[PROGRESS] STAGE1_AUDIT 100% (0/0)")
        audit = prog["stages"]["audit"]
        self.assertEqual("complete", audit["status"])
        self.assertEqual("skipped (0 new)", audit.get("note"))
        snap = _progress_snapshot(prog)
        audit_snap = next(s for s in snap["stages"] if s["key"] == "audit")
        self.assertEqual("skipped (0 new)", audit_snap.get("note"))

    def test_opencode_batch_ticks_advance_the_bar_without_completing_the_gates(self) -> None:
        progress = _new_progress()
        _apply_progress_line(progress, "[PROGRESS] STAGE1_GATES 2% (11/408)")
        _apply_progress_line(progress, "[PROGRESS] STAGE1_ANALYSIS 0% (0/397)")
        beginning = _progress_snapshot(progress)["overall"]["pct"]
        _apply_progress_line(progress, "[PROGRESS] STAGE1_ANALYSIS 50% (200/397)")
        snapshot = _progress_snapshot(progress)
        gate = next(stage for stage in snapshot["stages"] if stage["key"] == "gate")
        self.assertGreater(snapshot["overall"]["pct"], beginning)
        self.assertEqual(gate["done"], 11)
        self.assertEqual(gate["analysis"], {"done": 200, "total": 397, "active": True})
        _apply_progress_line(progress, "[PROGRESS] STAGE1_GATES 3% (12/408)")
        self.assertFalse(progress["stages"]["gate"]["analysis"]["active"])

    def test_overall_below_100_while_agent_runs(self) -> None:
        prog = _new_progress()
        for line in ("[PROGRESS] COLLECT 100% (35/35)",
                     "[PROGRESS] STAGE1_GATES 100% (1257/1257)",
                     "[PROGRESS] STAGE1_AUDIT 100% (0/0)",
                     "[PROGRESS] FINALIZE 100% (3/3)",
                     "✅ [STAGE 1 COMPLETE] done. Launching Stage 2: go"):
            _apply_progress_line(prog, line)
        _note_agent_activity(prog)
        snap = _progress_snapshot(prog)
        self.assertEqual("running", next(s for s in snap["stages"] if s["key"] == "agent")["status"])
        self.assertLess(snap["overall"]["pct"], 100)

    def test_completed_stage_elapsed_time_stops_at_completion(self) -> None:
        with patch("main.time.time", return_value=100.0) as clock:
            progress = _new_progress()
            _apply_progress_line(progress, "[PLAN] COLLECT total=3")
            clock.return_value = 110.0
            _apply_progress_line(progress, "[PROGRESS] COLLECT 100% (3/3)")
            clock.return_value = 150.0
            _apply_progress_line(progress, "[PROGRESS] STAGE1_GATES 100% (4/4)")
            snapshot = _progress_snapshot(progress)
        collect = next(stage for stage in snapshot["stages"] if stage["key"] == "collect")
        self.assertEqual(collect["elapsed_seconds"], 10.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
