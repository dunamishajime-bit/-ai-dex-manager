import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "ops"))
import disdex_hp_continuity as continuity


def nginx_site():
    protected = b"".join(
        (f"    location = /api/private/{n} {{\n"
         "        auth_request /__disdex_auth_probe_protected_readonly;\n"
         "        proxy_pass http://127.0.0.1:3001;\n    }\n").encode()
        for n in range(7)
    )
    return (b"server {\n"
            b"    location = /__disdex_auth_probe_protected_readonly {\n"
            b"        internal;\n"
            b"        proxy_pass http://127.0.0.1:3001/api/system/owner-session-probe;\n    }\n"
            + protected +
            b"    location / { \n        proxy_pass http://127.0.0.1:3001;\n    }\n"
            b"    location /rufus/ { proxy_pass http://127.0.0.1:8788; }\n"
            b"}\n")


class ContinuityTests(unittest.TestCase):
    def test_standby_only_changes_the_nine_hp_targets(self):
        old = nginx_site()
        new = continuity.standby_site(old)
        self.assertEqual(new.count(b"proxy_pass http://disdex_hp_continuity"), 9)
        self.assertIn(b"server 127.0.0.1:3001 backup;", new)
        normalized = new.split(b"}\n", 1)[1].replace(
            b"proxy_pass http://disdex_hp_continuity", b"proxy_pass http://127.0.0.1:3001"
        )
        self.assertEqual(normalized, old)

    def test_changed_auth_route_refuses_cutover(self):
        old = nginx_site().replace(b"/api/system/owner-session-probe;", b"/api/other;")
        with self.assertRaisesRegex(RuntimeError, "AUTH_UPSTREAM_CHANGED"):
            continuity.standby_site(old)

    def test_unexpected_hp_location_refuses_cutover(self):
        old = nginx_site().replace(b"127.0.0.1:3001;", b"127.0.0.1:3999;", 1)
        with self.assertRaisesRegex(RuntimeError, "PROXY_COUNT_CHANGED"):
            continuity.standby_site(old)

    def test_protected_route_removal_refuses_cutover(self):
        old = nginx_site().replace(b"auth_request /__disdex_auth_probe_protected_readonly;", b"", 1)
        with self.assertRaisesRegex(RuntimeError, "PROTECTED_LOCATIONS_CHANGED"):
            continuity.standby_site(old)

    def test_standby_inherits_active_service_and_uses_temporary_limits(self):
        service = "[Service]\nUser=deploy\nEnvironmentFile=/etc/disdex/hp.env\nExecStart=/usr/bin/node server.js\n"
        result = continuity.standby_unit_text(service).decode()
        self.assertTrue(result.startswith(service))
        self.assertIn("EnvironmentFile=/run/disdex-hp-standby.env\n", result)
        self.assertIn("MemoryMax=256M", result)
        self.assertIn("SuccessExitStatus=143", result)

    def test_service_hooks_are_never_replayed_by_standby(self):
        with self.assertRaisesRegex(RuntimeError, "UNSUPPORTED_SERVICE_LIFECYCLE"):
            continuity.standby_unit_text("[Service]\nExecStartPre=+/opt/do-something\n")

    def test_failed_nginx_reload_restores_original(self):
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory) / "nginx.conf"
            original = nginx_site()
            site.write_bytes(original)

            def write(path, body, unused_mode):
                path.write_bytes(body)

            with (patch.object(continuity, "SITE", site),
                  patch.object(continuity, "trusted_file", lambda path: path.stat()),
                  patch.object(continuity, "nginx_pid", return_value=610),
                  patch.object(continuity, "set_file", side_effect=write),
                  patch.object(continuity, "reload_and_drain",
                               side_effect=[RuntimeError("HP_CONTINUITY_PUBLIC_HTTP_FAILED"), None]) as reload):
                with self.assertRaisesRegex(RuntimeError, "PUBLIC_HTTP_FAILED"):
                    continuity.load_route(original, continuity.standby_site(original))
            self.assertEqual(site.read_bytes(), original)
            self.assertEqual(reload.call_count, 2)


if __name__ == "__main__":
    unittest.main()

