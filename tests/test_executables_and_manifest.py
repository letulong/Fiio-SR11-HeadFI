#!/usr/bin/env python3
import unittest, re, os, glob

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

class TestExecutablesAndManifest(unittest.TestCase):
    def test_referenced_executables_exist_in_source_and_manifest(self):
        pattern = re.compile(r'/usr/local/bin/([a-zA-Z0-9_.-]+)')
        referenced = set()

        # Scan text source files in src/
        for root, dirs, files in os.walk(os.path.join(REPO_ROOT, "src")):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                if f.endswith((".pyc", ".pyo", ".svg", ".png", ".jpg", ".tar", ".gz", ".json")):
                    continue
                fpath = os.path.join(root, f)
                try:
                    with open(fpath, "r", encoding="utf-8", errors="ignore") as fh:
                        for line in fh:
                            matches = pattern.findall(line)
                            for m in matches:
                                referenced.add(m)
                except Exception:
                    pass

        self.assertTrue(len(referenced) > 0, "Expected to find /usr/local/bin references")

        # Check that every referenced script exists in src/scripts/
        scripts_dir = os.path.join(REPO_ROOT, "src", "scripts")
        missing_in_source = []
        for name in sorted(referenced):
            src_file = os.path.join(scripts_dir, name)
            if not os.path.isfile(src_file):
                missing_in_source.append(name)

        self.assertEqual(
            missing_in_source, [],
            f"The following executables referenced via /usr/local/bin are missing in src/scripts/: {missing_in_source}"
        )

        # Check that deploy_client.py manifests all referenced executables
        deploy_client_path = os.path.join(REPO_ROOT, "tools", "deploy_client.py")
        with open(deploy_client_path, "r", encoding="utf-8") as f:
            deploy_code = f.read()

        missing_in_manifest = []
        for name in sorted(referenced):
            target_str = f"/usr/local/bin/{name}"
            if target_str not in deploy_code:
                missing_in_manifest.append(target_str)

        self.assertEqual(
            missing_in_manifest, [],
            f"The following executables are missing in tools/deploy_client.py manifest: {missing_in_manifest}"
        )
        self.assertIn("/scripts/airplay-detect-dac.sh", deploy_code)

    def test_build_v700_ota_excludes_appledouble_and_seeds_zs_tags(self):
        with open(os.path.join(REPO_ROOT, "build_v700_ota.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("zs_tags", src)
        self.assertIn("seed_file /usr/project/zenstream/bin/zs_tags", src)
        self.assertIn('"._*"', src)
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "build_v700_ota", os.path.join(REPO_ROOT, "build_v700_ota.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.preflight_inputs()

    def test_autonomous_flash_checks_top_level_manifest_md5(self):
        with open(os.path.join(REPO_ROOT, "tools", "autonomous_flash_v700.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('man.get("md5")', src)
        self.assertNotIn('(REC_FILE.name, "rec")', src)
        self.assertIn("connect_telnet(online_ip)", src)

if __name__ == "__main__":
    unittest.main()
