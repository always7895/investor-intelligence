"""v3.5.0 heartbeat cron prep (offline, fixture live config only): the 4-cron and the 3-cron render both pass the slot's verify_worker_binding."""
import subprocess, sys, tempfile, tomllib, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import v342_cycle as cycle

TOOL = REPO / "tools/golive/render_worker_config.py"
TEMPLATE = REPO / "cloud/wrangler.v342.production.template.toml"
LIVE = REPO / "tests/golive/fixtures/live-dummy.toml"
FOUR = ["0 2 * * *", "0 10 * * *", "0 18 * * *", "40 * * * *"]


class HeartbeatCron(unittest.TestCase):
    def render(self, d: Path, template: Path, name: str) -> Path:
        out = d / name
        p = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--template", str(template), "--live", str(LIVE), "--out", str(out)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stderr)
        return out

    def check(self, d: Path, rendered: Path) -> list:
        root = d / ("root-" + rendered.name)
        (root / "cloud").mkdir(parents=True)
        (root / "cloud/wrangler.v342.production.toml").write_bytes(rendered.read_bytes())
        cycle.verify_worker_binding(root)   # raises CycleDenied on V342_DEPLOYED_WORKER_BINDING_MISMATCH
        return tomllib.loads(rendered.read_text(encoding="utf-8"))["triggers"]["crons"]

    def test_four_cron_render_accepted_three_cron_template_refused(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            self.assertEqual(self.check(d, self.render(d, TEMPLATE, "r4.toml")), FOUR)
            tpl3 = d / "tpl3.toml"
            text = TEMPLATE.read_text(encoding="utf-8")
            self.assertIn(', "40 * * * *"', text)
            tpl3.write_text(text.replace(', "40 * * * *"', ""), encoding="utf-8")
            p = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--template", str(tpl3), "--live", str(LIVE), "--out", str(d / "r3.toml"),
                                "--entry", str(REPO / "cloud/src/v213/v342-production-worker.ts")], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(p.returncode, 1)
            self.assertIn("RENDER_TEMPLATE_CRONS_NOT_THE_FOUR", p.stderr)


if __name__ == "__main__":
    unittest.main()
