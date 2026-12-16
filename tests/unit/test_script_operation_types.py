"""
The page check in static/js/script.js (OPERATION_TYPES, used by checkCalculation) must
list exactly the operation types the server accepts (CalculationType). If a type is
added on one side only (Phase 8 adds new ones), the pages would refuse a valid type or
send one the server rejects. The JavaScript itself is tested in tests/js/.
"""
import re
from pathlib import Path

from app.schemas.calculation import CalculationType

SCRIPT = Path(__file__).resolve().parents[2] / "static" / "js" / "script.js"


def test_page_operation_types_match_the_server():
    match = re.search(r"const OPERATION_TYPES = \[([^\]]*)\];", SCRIPT.read_text())
    assert match, "OPERATION_TYPES not found in static/js/script.js"
    page_types = re.findall(r"'([^']*)'", match.group(1))
    assert page_types == [t.value for t in CalculationType]
