import ast
import base64
import io
import re
import stat
import tempfile
import tokenize
import unittest
import zipfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


def _extract_safe_zip_func():
    wiz_path = REPO_ROOT / "src" / "wilsung_ai" / "installer_wizard.py"
    src = wiz_path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(wiz_path))
    wanted = {"MAX_ZIP_FILES", "MAX_ZIP_UNCOMPRESSED_BYTES", "encode_powershell_command", "safe_extract_zip"}
    selected = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            selected.append(node)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id in wanted:
                    selected.append(node)
    mod = ast.Module(body=selected, type_ignores=[])
    ns = {"base64": base64, "stat": stat, "zipfile": zipfile, "Path": Path}
    exec(compile(mod, str(wiz_path), "exec"), ns)
    return ns["safe_extract_zip"], ns["encode_powershell_command"]


class TestInstallerAndRepoAudit(unittest.TestCase):
    def test_safe_extract_zip_blocks_zip_slip_and_symlinks(self) -> None:
        safe_extract_zip, encode_powershell_command = _extract_safe_zip_func()

        encoded = encode_powershell_command("Write-Output 'ok'")
        decoded = base64.b64decode(encoded).decode("utf-16-le")
        self.assertEqual(decoded, "Write-Output 'ok'")

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            evil_zip = tdp / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../../escaped.txt", "pwned")
            with self.assertRaises(ValueError):
                safe_extract_zip(evil_zip, tdp / "out1")

            abs_zip = tdp / "abs.zip"
            with zipfile.ZipFile(abs_zip, "w") as zf:
                zf.writestr("/etc/passwd", "x")
            with self.assertRaises(ValueError):
                safe_extract_zip(abs_zip, tdp / "out2")

            sym_zip = tdp / "sym.zip"
            with zipfile.ZipFile(sym_zip, "w") as zf:
                zi = zipfile.ZipInfo("link.txt")
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(ValueError):
                safe_extract_zip(sym_zip, tdp / "out3")

            good_zip = tdp / "good.zip"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("WilsungAI.exe", b"MZ")
                zf.writestr("assets/logo.png", b"PNG")
            count = safe_extract_zip(good_zip, tdp / "out_ok")
            self.assertEqual(count, 2)
            self.assertTrue((tdp / "out_ok" / "WilsungAI.exe").exists())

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

        logo_path = REPO_ROOT / "assets" / "wilsung_ai_logo.png"
        ico_path = REPO_ROOT / "assets" / "wilsung_ai.ico"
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
