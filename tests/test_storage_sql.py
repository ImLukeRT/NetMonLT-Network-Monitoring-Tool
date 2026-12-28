"""No value ever becomes part of the text of a query.

Values always travel separately, as "?" parameters. A few queries do put text in: fixed column
lists, a row of question marks, or one of a few conditions written in the code. This lists every
name used that way, so a new one fails here until somebody has looked at it.
"""

import ast
import re

from helpers import REPO_ROOT

TREE = ast.parse((REPO_ROOT / "src/netmonlt/storage.py").read_text(encoding="utf-8"))
REVIEWED = {
    "_INCIDENT_COLUMNS", "_EVENT_COLUMNS", "_QOS_COLUMNS", "_STATE_COLUMNS", "_WIFI_COLUMNS",
    "self._ARCHIVED",  # constants
    "placeholders",  # "?,?,?"
    "sql", "order", "where",  # chosen from text in the function, never from the caller's text
    "query",  # from the same dictionary as "table"
    "SCHEMA", "_LATEST",
    "table",  # one of two names in a dictionary in the function
}


QUESTION_MARKS = re.compile(r"', '\.join\('\?' \* \d+\)")


def put_into(query: ast.expr) -> set[str]:
    """What a query's text is made of, apart from text written in place."""
    if isinstance(query, ast.Constant):
        return set()
    if isinstance(query, ast.BinOp) and isinstance(query.op, ast.Add):
        return put_into(query.left) | put_into(query.right)
    if isinstance(query, ast.JoinedStr):
        return set().union(*(put_into(part) for part in query.values))
    if isinstance(query, ast.FormattedValue):
        return put_into(query.value)
    text = ast.unparse(query)
    return set() if QUESTION_MARKS.fullmatch(text) else {text}


def test_only_reviewed_names_go_into_the_text_of_a_query():
    used = set()
    for call in ast.walk(TREE):
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr in ("execute", "executemany", "executescript")):
            used |= put_into(call.args[0])
    assert used <= REVIEWED, used - REVIEWED


def test_the_column_lists_are_constants():
    names = {name for name in REVIEWED if name.startswith("_")}
    constant = {t.id for node in TREE.body if isinstance(node, ast.Assign)
                for t in node.targets if isinstance(t, ast.Name)
                and all(isinstance(n, (ast.Constant, ast.BinOp, ast.Add, ast.JoinedStr))
                        for n in ast.walk(node.value))}
    assert names <= constant, names - constant
