import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_and_paper_numbers_match_result_files():
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "paper_numbers.py"), "--check"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
