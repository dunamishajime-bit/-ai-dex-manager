import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "ops" / "deploy"))
import disdex_stable4_dd_writer_repair as repair


def hold():
    return b"unchanged", {}, "verified"


class DdWriterRepairTests(unittest.TestCase):
    def test_repaired_writer_keeps_accounting_identity_and_single_get_only_process(self):
        unit = repair.writer_repair_unit().decode()
        self.assertIn("WorkingDirectory=" + (repair.BASE / repair.ACCOUNTING_SOURCE).as_posix(), unit)
        self.assertIn("DISDEX_RELEASE_SHA=" + repair.ACCOUNTING_SOURCE, unit)
        self.assertIn("DISDEX_RUNTIME_COMMIT_SHA=" + repair.RUNTIME, unit)
        self.assertIn((repair.BASE / repair.RUNTIME / "scripts/disdex-stable4-live-dd-writer.ts").as_posix(), unit)
        self.assertEqual(unit.count("/run/disdex-stable4-live-dd/writer.lock"), 1)
        self.assertIn("ProtectSystem=strict", unit)

    def test_preview_reads_the_venue_without_installing_proof_or_restarting(self):
        with (
            patch.object(repair, "verify_inputs", return_value=(b"unit", Path("/release"))),
            patch.object(repair.Path, "read_bytes", return_value=b"{}"),
            patch.object(repair, "run", side_effect=["17", "enabled"]) as systemd,
            patch.object(repair, "signed_witness", return_value={"ownedFills": 2, "incomeRows": 5}),
            patch.object(repair, "read_current_writer_unit", return_value=b"unit"),
            patch.object(repair, "install_proof") as install,
            patch.object(repair, "replace_writer_unit") as replace,
        ):
            output = repair.repair_existing_writer({}, hold, "321", preview=True)
        self.assertEqual(output["status"], "STABLE4_DD_WRITER_REPAIR_PREFLIGHT_PASS")
        self.assertFalse(output["ordersEnabled"])
        self.assertEqual([output[k] for k in ("ordersSent", "cancelsSent", "positionChangesSent")], [0, 0, 0])
        install.assert_not_called()
        replace.assert_not_called()
        self.assertEqual(len(systemd.call_args_list), 2)

    def test_an_unhealthy_new_writer_restores_only_the_previous_unit_and_local_proof(self):
        with (
            patch.object(repair, "verify_inputs", return_value=(b"old", Path("/release"))),
            patch.object(repair.Path, "read_bytes", return_value=b"{}"),
            patch.object(repair.Path, "unlink") as unlink,
            patch.object(repair, "run", side_effect=["17", "enabled", "", "0", "", "", "19", "", "", ""]) as systemd,
            patch.object(repair, "signed_witness", return_value={"proof": {}, "ownedFills": 2, "incomeRows": 5}),
            patch.object(repair, "read_current_writer_unit", return_value=b"old"),
            patch.object(repair, "save_previous_unit") as archive,
            patch.object(repair, "install_proof", return_value=b"proof"),
            patch.object(repair, "root_bytes", return_value=b"proof"),
            patch.object(repair, "observe_writer", side_effect=RuntimeError("DD_MARK_INCOMPLETE")),
            patch.object(repair, "replace_writer_unit") as replace,
        ):
            with self.assertRaisesRegex(RuntimeError, "DD_MARK_INCOMPLETE"):
                repair.repair_existing_writer({}, hold, "321")
        archive.assert_called_once_with(b"old", "321")
        self.assertEqual(replace.call_args_list[0].args, (b"old", repair.writer_repair_unit()))
        self.assertEqual(replace.call_args_list[1].args, (repair.writer_repair_unit(), b"old"))
        unlink.assert_called_once()
        self.assertEqual(systemd.call_args.args, ("/usr/bin/systemctl", "start", repair.UNIT))


if __name__ == "__main__":
    unittest.main()
