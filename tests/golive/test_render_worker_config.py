"""Renderer tests (dummy fixtures only). Run: python -I -B tests/golive/test_render_worker_config.py"""
import json, os, re, subprocess, sys, tempfile, tomllib, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools/golive/render_worker_config.py"
FIX = REPO / "tests/golive/fixtures"
ENTRY = REPO / "cloud/src/v213/v342-production-worker.ts"
TEMPLATE = FIX / "worker.template.toml"
LIVE = FIX / "live-dummy.toml"
SECRETS = ["dummy-live-worker-qq91", "aaaaaaaaaaaaaaaaaaaaaaaaaaaadummy1", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbdummy2", "DUMMYCARRY", "DUMMYLIVEONLY", "96142af4"]


def run(template=TEMPLATE, live=LIVE, out=None, entry=ENTRY):
    p = subprocess.run([sys.executable, "-I", "-B", str(TOOL), "--template", str(template), "--live", str(live), "--out", str(out), "--entry", str(entry)],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, p.stderr


class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="rwc-"))
        self.out = self.d / "out" / "rendered.toml"

    def live_variant(self, mutate):
        txt = LIVE.read_text(encoding="utf-8")
        p = self.d / "live-variant.toml"
        p.write_text(mutate(txt), encoding="utf-8")
        return p

    def assertNoValues(self, *streams):
        for s in streams:
            for v in SECRETS:
                self.assertNotIn(v, s)

    def test_happy_path(self):
        rc, so, se = run(out=self.out)
        self.assertEqual(rc, 0, se)
        c = tomllib.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(c["name"], "dummy-live-worker-qq91")
        ids = {x["binding"]: x["id"] for x in c["kv_namespaces"]}
        self.assertEqual(ids["TENANT_PRIVATE_CACHE"], "aaaaaaaaaaaaaaaaaaaaaaaaaaaadummy1")
        self.assertEqual(ids["EPHEMERAL_SECURITY_CACHE"], "bbbbbbbbbbbbbbbbbbbbbbbbbbbbdummy2")
        self.assertEqual(ids["PUBLIC_CACHE"], "96142af40b5d4213862d5483fe3a66da")
        t = tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(c["main"], t["main"])
        self.assertEqual(c["compatibility_date"], t["compatibility_date"])
        self.assertEqual(c["triggers"], t["triggers"])
        self.assertEqual(c["durable_objects"], t["durable_objects"])
        self.assertEqual(c["migrations"], t["migrations"])
        v = c["vars"]
        self.assertEqual(v["V213_LINE_ACCESS_MODE"], "all_friends")
        self.assertEqual(v["V21_SCHEDULED_PUSH_ENABLED"], "true")
        self.assertEqual(v["GENERAL_QA_ENABLED"], t["vars"]["GENERAL_QA_ENABLED"])      # template wins
        self.assertEqual(v["V342_SEC_ONLY_MODE"], "true")
        for k in ("V21_OWNER_PAIRING_ENABLED", "MAX_WEBHOOK_AGE_SECONDS", "MAX_REQUESTS_PER_MINUTE", "V213_FRIEND_QA_GLOBAL_INFLIGHT", "V213_FRIEND_QA_QUEUE_MAX",
                  "V213_FRIEND_QA_ACQUIRE_WAIT_MS", "V213_FRIEND_JOB_WRITES_PER_DAY", "PUBLIC_DATA_MAX_AGE_SECONDS", "OPTION_DATA_MAX_AGE_SECONDS"):
            self.assertIn(k, v)
        self.assertEqual(v["MAX_WEBHOOK_AGE_SECONDS"], "777")
        for k in ("LOCAL_LLM_BASE_URL", "FREE_RELAY_MAX_TTL_SECONDS", "V213_BROADCAST_MODE"):
            self.assertNotIn(k, v)
            self.assertIn(k, so)                       # dropped NAMES are listed
        m = re.search(r"RENDER_VARS_DROPPED (\S+)", so)
        self.assertEqual(sorted(m.group(1).split(",")), ["FREE_RELAY_MAX_TTL_SECONDS", "LOCAL_LLM_BASE_URL", "V213_BROADCAST_MODE"])
        self.assertTrue(re.search(r"RENDER_OK sha256=[0-9a-f]{64}", so))
        self.assertNoValues(so, se)

    def test_v352_ux_flag_is_kept_when_live_has_it_and_absent_otherwise(self):
        live = self.live_variant(lambda s: s.replace("[vars]\n", '[vars]\nV352_UX = "1"\n', 1))
        self.assertIn('V352_UX = "1"', live.read_text(encoding="utf-8"))
        rc, so, se = run(live=live, out=self.out)
        self.assertEqual(rc, 0, se)
        v = tomllib.loads(self.out.read_text(encoding="utf-8"))["vars"]
        self.assertEqual(v["V352_UX"], "1")
        self.assertIn("V352_UX", re.search(r"RENDER_VARS_KEPT (\S+)", so).group(1).split(","))
        self.assertNotIn("V352_UX", re.search(r"RENDER_VARS_DROPPED (\S+)", so).group(1).split(","))
        out2 = self.d / "o2.toml"
        rc, so, se = run(out=out2)                          # live without the flag: nothing is invented
        self.assertEqual(rc, 0, se)
        self.assertNotIn("V352_UX", tomllib.loads(out2.read_text(encoding="utf-8"))["vars"])

    def test_toggles_absent(self):
        live = self.live_variant(lambda s: s.replace('V213_LINE_ACCESS_MODE = "all_friends"\n', "").replace('V21_SCHEDULED_PUSH_ENABLED = "true"\n', ""))
        rc, so, se = run(live=live, out=self.out)
        self.assertEqual(rc, 0, se)
        v = tomllib.loads(self.out.read_text(encoding="utf-8"))["vars"]
        self.assertNotIn("V213_LINE_ACCESS_MODE", v)
        self.assertNotIn("V21_SCHEDULED_PUSH_ENABLED", v)      # the template's own value does NOT leak in: live absence is preserved

    def test_toggles_present_other_values(self):
        live = self.live_variant(lambda s: s.replace('"all_friends"', '"owner_only"').replace('V21_SCHEDULED_PUSH_ENABLED = "true"', 'V21_SCHEDULED_PUSH_ENABLED = "false"'))
        rc, so, se = run(live=live, out=self.out)
        self.assertEqual(rc, 0, se)
        v = tomllib.loads(self.out.read_text(encoding="utf-8"))["vars"]
        self.assertEqual((v["V213_LINE_ACCESS_MODE"], v["V21_SCHEDULED_PUSH_ENABLED"]), ("owner_only", "false"))

    def refuse(self, live=None, template=TEMPLATE, entry=ENTRY, code=""):
        rc, so, se = run(template=template, live=live or LIVE, out=self.out, entry=entry)
        self.assertEqual(rc, 1)
        self.assertIn("RENDER_REFUSED " + code, se)
        self.assertFalse(self.out.exists())
        self.assertNoValues(so, se)

    def test_refusals(self):
        dup = self.live_variant(lambda s: s + '\n[[kv_namespaces]]\nbinding = "PUBLIC_CACHE"\nid = "cccccccccccccccccccccccccccdummy3"\n')
        self.refuse(dup, code="RENDER_LIVE_KV_BINDING_NOT_EXACTLY_ONCE:PUBLIC_CACHE")
        miss = self.live_variant(lambda s: s.replace('binding = "EPHEMERAL_SECURITY_CACHE"', 'binding = "SOMETHING_ELSE"'))
        self.refuse(miss, code="RENDER_LIVE_KV_BINDING_NOT_EXACTLY_ONCE:EPHEMERAL_SECURITY_CACHE")
        mig = self.live_variant(lambda s: s + '\n[[migrations]]\ntag = "v999-unknown"\nnew_sqlite_classes = ["X"]\n')
        self.refuse(mig, code="RENDER_LIVE_LAST_MIGRATION_NOT_IN_TEMPLATE")
        cls = self.live_variant(lambda s: s.replace('class_name = "V213FreeRelayRoute"', 'class_name = "V213GoneClass"'))
        self.refuse(cls, code="RENDER_LIVE_DO_CLASS_NOT_EXPORTED:")
        nogate = self.d / "template-nogate.toml"
        t = TEMPLATE.read_text(encoding="utf-8")
        nogate.write_text(t.replace('name = "V213_FRIEND_QA_GATE"', 'name = "V213_OTHER_GATE"'), encoding="utf-8")
        self.refuse(template=nogate, code="RENDER_ALL_FRIENDS_WITHOUT_FRIEND_GATE")
        noname = self.live_variant(lambda s: s.replace('name = "dummy-live-worker-qq91"\n', "", 1))
        self.refuse(noname, code="RENDER_LIVE_NAME_MISSING")

    def test_out_rules(self):
        rc, so, se = run(out=self.out)
        self.assertEqual(rc, 0, se)
        rc2, so2, se2 = run(out=self.out)             # same bytes: idempotent
        self.assertEqual(rc2, 0, se2)
        self.out.write_text("different", encoding="utf-8")
        rc3, so3, se3 = run(out=self.out)
        self.assertEqual(rc3, 1)
        self.assertIn("RENDER_OUT_EXISTS_DIFFERENT", se3)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "different")
        root = self.d / "InvestorIntelligence"
        (root / "V213Runtime").mkdir(parents=True)
        rc4, so4, se4 = run(out=root / "worker.toml")
        self.assertEqual(rc4, 1)
        self.assertIn("RENDER_OUT_INSIDE_INSTALL_ROOT", se4)
        rc5, so5, se5 = run(out=root / "V213Runtime" / "cloud" / "x.toml")
        self.assertEqual(rc5, 1)
        self.assertEqual([p.name for p in (self.d / "out").glob("*.tmp")], [])

    def test_rendered_passes_package_verify_worker_binding(self):
        rc, so, se = run(out=self.out)
        self.assertEqual(rc, 0, se)
        root = self.d / "root"
        (root / "cloud").mkdir(parents=True)
        (root / "cloud" / "wrangler.v342.production.toml").write_bytes(self.out.read_bytes())
        code = ("import sys;sys.dont_write_bytecode=True;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                "import v342_cycle as c;c.verify_worker_binding(Path(sys.argv[2]))")
        p = subprocess.run([sys.executable, "-B", "-c", code, str(REPO / "scripts"), str(root)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stderr[-300:])
        # control: the binding check really rejects a wrong public namespace id
        bad = self.out.read_text(encoding="utf-8").replace("96142af40b5d4213862d5483fe3a66da", "0" * 32)
        (root / "cloud" / "wrangler.v342.production.toml").write_text(bad, encoding="utf-8")
        p = subprocess.run([sys.executable, "-B", "-c", code, str(REPO / "scripts"), str(root)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(p.returncode, 0)

    def test_real_four_cron_template_passes_binding_and_three_cron_template_is_refused(self):
        real = REPO / "cloud/wrangler.v342.production.template.toml"
        three = self.d / "three.toml"
        three.write_text(TEMPLATE.read_text(encoding="utf-8").replace(', "40 * * * *"', ""), encoding="utf-8")
        code = ("import sys;sys.dont_write_bytecode=True;from pathlib import Path;sys.path.insert(0,sys.argv[1]);"
                "import v342_cycle as c;c.verify_worker_binding(Path(sys.argv[2]))")
        rc3, so3, se3 = run(template=three, out=self.d / "r3.toml")
        self.assertEqual(rc3, 1)
        self.assertIn("RENDER_TEMPLATE_CRONS_NOT_THE_FOUR", se3)
        self.assertFalse((self.d / "r3.toml").exists())
        for name, tpl, n in (("real", real, 4),):
            out = self.d / (name + ".toml")
            rc, so, se = run(template=tpl, out=out)
            self.assertEqual(rc, 0, se)
            self.assertEqual(len(tomllib.loads(out.read_text(encoding="utf-8"))["triggers"]["crons"]), n)
            root = self.d / ("root-" + name)
            (root / "cloud").mkdir(parents=True)
            (root / "cloud" / "wrangler.v342.production.toml").write_bytes(out.read_bytes())
            p = subprocess.run([sys.executable, "-B", "-c", code, str(REPO / "scripts"), str(root)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(p.returncode, 0, name + p.stderr[-300:])

    def test_no_value_in_output_on_every_path(self):
        for live in (LIVE, self.live_variant(lambda s: s + "\n[[migrations]]\ntag = 'zzz'\n")):
            rc, so, se = run(live=live, out=self.d / ("o%d.toml" % abs(hash(str(live)) % 1000)))
            self.assertNoValues(so, se)


if __name__ == "__main__":
    unittest.main(verbosity=1)
