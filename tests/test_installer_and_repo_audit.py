import ast
import io
import re
import tokenize
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestInstallerAndRepoAudit(unittest.TestCase):
    def test_no_av_trigger_patterns_and_setup_packaging_integrity(self) -> None:
        self.assertFalse((REPO_ROOT / "src" / "wirsung_ai" / "installer_wizard.py").exists())

        forbidden_in_src = (
            "powershell",
            "wscript.shell",
            "-encodedcommand",
            "executionpolicy",
            "import subprocess",
        )
        for pf in sorted((REPO_ROOT / "src").rglob("*.py")):
            low = pf.read_text(encoding="utf-8").lower()
            for term in forbidden_in_src:
                self.assertNotIn(term, low, f"Forbidden AV-trigger pattern '{term}' found in {pf.relative_to(REPO_ROOT)}")

        lic_txt = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("GNU GENERAL PUBLIC LICENSE", lic_txt)
        self.assertIn("Version 3, 29 June 2007", lic_txt)
        self.assertGreater(len(lic_txt), 30000)

        privacy_txt = (REPO_ROOT / "PRIVACY.md").read_text(encoding="utf-8")
        self.assertIn("AES-256-GCM", privacy_txt)
        self.assertIn("disabled by default", privacy_txt)

        security_txt = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
        self.assertIn("SHA256SUMS.txt", security_txt)
        self.assertIn("SignPath Foundation", security_txt)
        proto_doc = REPO_ROOT / "docs" / "LOCAL_DAEMON_PROTOCOL.md"
        self.assertTrue(proto_doc.exists())
        proto_txt = proto_doc.read_text(encoding="utf-8")
        self.assertIn("/v1/health", proto_txt)
        self.assertIn("/v1/forecast", proto_txt)

        readme_txt = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(
            "Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).",
            readme_txt,
        )
        self.assertIn("## Code Signing Policy", readme_txt)
        self.assertIn("PRIVACY.md", readme_txt)

        ver_file = REPO_ROOT / "packaging" / "windows" / "version_info.txt"
        self.assertTrue(ver_file.exists())
        ver_txt = ver_file.read_text(encoding="utf-8")
        self.assertIn("Wirsung AI", ver_txt)
        self.assertIn("0.6.0.0", ver_txt)

        iss_file = REPO_ROOT / "packaging" / "windows" / "wirsung_installer.iss"
        self.assertTrue(iss_file.exists())
        iss_txt = iss_file.read_text(encoding="utf-8")
        self.assertIn('MyAppVersion "0.6.0"', iss_txt)
        self.assertIn("VersionInfoCompany", iss_txt)
        self.assertIn("LicenseFile=..\\..\\LICENSE", iss_txt)
        self.assertIn("CloseApplications=yes", iss_txt)

        rel_yml = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("--noupx", rel_yml)
        self.assertIn("--version-file packaging/windows/version_info.txt", rel_yml)
        self.assertIn("signpath/github-action-submit-signing-request@v2", rel_yml)
        self.assertIn("SHA256SUMS.txt", rel_yml)
        self.assertNotIn("Windows-Installer", rel_yml)
        self.assertNotIn("Windows-Portable", rel_yml)
        for line in rel_yml.splitlines():
            stripped = line.strip()
            if stripped.startswith("if:"):
                self.assertNotIn("secrets.", stripped)

    def test_python_ast_style_and_syntax(self) -> None:
        py_files = sorted((REPO_ROOT / "src").rglob("*.py")) + sorted((REPO_ROOT / "tests").rglob("*.py"))
        self.assertGreaterEqual(len(py_files), 15)
        for pf in py_files:
            src = pf.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(pf))
            for node in ast.walk(tree):
                self.assertNotIsInstance(node, ast.IfExp, f"Ternary operator found in {pf}:{getattr(node, 'lineno', 0)}")
            for tok_type, tok_str, start, _, _ in tokenize.generate_tokens(io.StringIO(src).readline):
                self.assertNotEqual(tok_type, tokenize.COMMENT, f"Comment found in {pf}:{start[0]} -> {tok_str}")

    def test_no_secrets_or_personal_data_in_repository(self) -> None:
        secret_patterns = {
            "github_pat": re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
            "aws_key": re.compile(r"AKIA[0-9A-Z]{16}"),
            "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
            "real_tr_phone": re.compile(r"\+905\d{9}"),
            "win_user_path": re.compile(r"[A-Za-z]:\\Users\\[^\\\"\' \t\r\n]+", re.IGNORECASE),
        }
        text_exts = {".py", ".json", ".md", ".yml", ".yaml", ".toml", ".txt", ".iss", ".sh", ".desktop", ""}
        for p in sorted(REPO_ROOT.rglob("*")):
            if not p.is_file():
                continue
            if p.resolve() == Path(__file__).resolve():
                continue
            if p.suffix.lower() not in text_exts and p.name not in ("LICENSE", ".gitignore"):
                continue
            try:
                content = p.read_text(encoding="utf-8")
            except Exception:
                continue
            for label, pat in secret_patterns.items():
                match = pat.search(content)
                self.assertIsNone(match, f"Sensitive pattern [{label}] leaked in {p.relative_to(REPO_ROOT)}")

    def test_brand_assets_and_retina_gifs_quality(self) -> None:
        from PIL import Image

        logo_path = REPO_ROOT / "assets" / "wirsung_ai_logo.png"
        ico_path = REPO_ROOT / "assets" / "wirsung_ai.ico"
        self.assertTrue(logo_path.exists())
        self.assertTrue(ico_path.exists())
        with Image.open(logo_path) as logo:
            self.assertGreaterEqual(logo.size[0], 512)
            self.assertGreaterEqual(logo.size[1], 512)
        with Image.open(ico_path) as ico:
            self.assertGreaterEqual(ico.size[0], 256)

        for gif_name in ("step1_open_share.gif", "step2_add_follower.gif", "step3_sign_in.gif", "smart_notch_demo.gif"):
            gp = REPO_ROOT / "assets" / "guides" / gif_name
            self.assertTrue(gp.exists(), f"Missing GIF: {gif_name}")
            with Image.open(gp) as im:
                self.assertEqual(im.size, (720, 440), f"GIF must be 2x Retina 720x440: {gif_name}")
                self.assertGreaterEqual(getattr(im, "n_frames", 1), 10)


if __name__ == "__main__":
    unittest.main()
