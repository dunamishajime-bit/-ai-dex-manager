import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "scripts/ops/disdex_hp_data_link_source_guard.py"
if not MODULE.exists():
    MODULE = Path(__file__).with_name("disdex_hp_data_link_source_guard.py")
spec = importlib.util.spec_from_file_location("hp_source_guard", MODULE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class HpDataSourceGuardTest(unittest.TestCase):
    def test_accepts_only_declared_backend_changes(self):
        before = {"app/page.tsx": "ui", "lib/server/pinned-runtime-display.ts": "old"}
        after = {**before, "lib/server/pinned-runtime-display.ts": "new",
                 "lib/aster-official-history-snapshot.ts": "new"}
        self.assertEqual(guard.validate_changes(before, after),
                         ["lib/aster-official-history-snapshot.ts", "lib/server/pinned-runtime-display.ts"])

    def test_rejects_frontend_auth_trading_workflows_and_arbitrary_tests(self):
        for path in ("app/page.tsx", "components/Header.tsx", "app/globals.css", "public/logo.svg",
                     "lib/server/session-auth.ts", "lib/aster-v3-client.ts", "lib/aster-shared-nonce.ts",
                     "package-lock.json", ".github/workflows/disdex-hp-approval-ui-production-deploy.yml",
                     "tests/unrelated.test.ts"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "OUT_OF_SCOPE"):
                guard.validate_changes({path: "before"}, {path: "after"})

    def test_rejects_deletions_and_mode_changes_outside_scope(self):
        with self.assertRaisesRegex(ValueError, "OUT_OF_SCOPE"):
            guard.validate_changes({"public/logo.svg": "100644 blob abc"}, {})
        with self.assertRaisesRegex(ValueError, "OUT_OF_SCOPE"):
            guard.validate_changes({"app/page.tsx": "100644 blob abc"}, {"app/page.tsx": "120000 blob abc"})

    def test_owner_route_authentication_is_protected_inside_allowed_files(self):
        source = ('import { requestHasSignedOwnerSession } from "@/lib/server/session-auth";\n'
                  'export const dynamic = "force-dynamic";\n'
                  'export async function GET(req: NextRequest) {\n'
                  '  if (!requestHasSignedOwnerSession(req)) return NextResponse.json({ok:false},{status:401});\n'
                  '  try { return response; } catch {}\n}\n')
        signature = guard.owner_guard_signature(source)
        self.assertEqual(signature, guard.owner_guard_signature(source.replace("return response", "return anotherResponse")))
        for changed in (source.replace('status:401', 'status:200'),
                        source.replace('!requestHasSignedOwnerSession(req)', 'false'),
                        source.replace('  if (!requestHasSignedOwnerSession(req)) return NextResponse.json({ok:false},{status:401});\n', '')):
            with self.assertRaises(ValueError):
                guard.owner_guard_signature(changed)
        self.assertNotEqual(signature, guard.owner_guard_signature(source + '\nexport const POST = GET;\n'))

    def test_generated_next_types_accept_only_the_known_declarations(self):
        source = ('/// <reference types="next" />\n'
                  '/// <reference types="next/image-types/global" />\n'
                  'import "./.next/types/routes.d.ts";\n\n'
                  '// NOTE: This file should not be edited\n'
                  '// see https://nextjs.org/docs/app/api-reference/config/typescript for more information.\n')
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            self.assertIsNone(guard.validate_generated_next_types(repo))
            path = repo / "next-env.d.ts"
            path.write_text(source, encoding="utf-8")
            self.assertEqual(len(guard.validate_generated_next_types(repo)), 64)
            path.write_text(source + 'import "./app/page.tsx";\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "GENERATED_TYPES_CHANGED"):
                guard.validate_generated_next_types(repo)

    def test_checkout_sha_and_dirty_build_inputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], text=True,
                                               stderr=subprocess.DEVNULL).strip()
            git("init")
            (repo / "page.txt").write_text("original", encoding="utf-8")
            git("add", "page.txt")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "fixture")
            sha = git("rev-parse", "HEAD")
            self.assertEqual(set(guard.tree(repo, sha)), {"page.txt"})
            with self.assertRaisesRegex(ValueError, "SHA_MISMATCH"):
                guard.tree(repo, "a" * 40)
            (repo / "extra.txt").write_text("untracked input", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "NOT_CLEAN"):
                guard.tree(repo, sha)
            (repo / "extra.txt").unlink()
            (repo / "page.txt").write_text("modified input", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "NOT_CLEAN"):
                guard.tree(repo, sha)

    def test_hidden_index_flags_cannot_hide_a_modified_build_input(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], text=True,
                                               stderr=subprocess.DEVNULL).strip()
            git("init")
            (repo / "page.txt").write_text("original", encoding="utf-8")
            git("add", "page.txt")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "fixture")
            sha = git("rev-parse", "HEAD")
            for flag, reset in (("--assume-unchanged", "--no-assume-unchanged"),
                                ("--skip-worktree", "--no-skip-worktree")):
                git("update-index", flag, "page.txt")
                (repo / "page.txt").write_text("hidden modification", encoding="utf-8")
                self.assertEqual(git("status", "--porcelain"), "")
                with self.assertRaisesRegex(ValueError, "HIDDEN_INDEX_FLAG"):
                    guard.tree(repo, sha)
                (repo / "page.txt").write_text("original", encoding="utf-8")
                git("update-index", reset, "page.txt")

    def test_ignored_source_and_environment_files_cannot_hide_build_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args], text=True,
                                               stderr=subprocess.DEVNULL).strip()
            git("init")
            (repo / ".gitignore").write_text("*.local\nnode_modules/\n.next/\n", encoding="utf-8")
            git("add", ".gitignore")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "fixture")
            sha = git("rev-parse", "HEAD")
            (repo / "node_modules").mkdir()
            (repo / "node_modules" / "dependency.js").write_text("installed", encoding="utf-8")
            guard.tree(repo, sha)
            (repo / ".env.local").write_text("BUILD_INPUT=changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "IGNORED_BUILD_INPUT"):
                guard.tree(repo, sha)


if __name__ == "__main__":
    unittest.main()
