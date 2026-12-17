"""Run a .sql file on SQLite: each statement in turn, query results printed as tables (WESLA's code runner)."""
import re
import sqlite3
import sys

text = open(sys.argv[1], encoding="utf-8").read()
# MySQL and PostgreSQL words SQLite doesn't have
text = re.sub(r"\bAUTO_INCREMENT\b", "", text, flags=re.I)
text = re.sub(r"\b(?:BIG)?SERIAL\b", "INTEGER", text, flags=re.I)
text = re.sub(r"\)\s*(?:ENGINE|DEFAULT\s+CHARSET|CHARSET)\s*=[^;]*;", ");", text, flags=re.I)
text = re.sub(r"^\s*(?:USE\s+\w+|CREATE\s+DATABASE[^;]*|DROP\s+DATABASE[^;]*)\s*;", "", text, flags=re.I | re.M)
db = sqlite3.connect("database.db")
COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def table(cursor):
    rows = cursor.fetchall()
    names = [d[0] for d in cursor.description]
    cells = [["NULL" if v is None else str(v) for v in row] for row in rows]
    widths = [max([len(n)] + [len(r[i]) for r in cells]) for i, n in enumerate(names)]
    line = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    show = lambda values: "| " + " | ".join(v.ljust(w) for v, w in zip(values, widths)) + " |"
    print(line, show(names), line, *map(show, cells), line, sep="\n")
    print(f"({len(rows)} row{'s' if len(rows) != 1 else ''})\n")


def run(statement, number):
    try:
        cursor = db.execute(statement)
    except sqlite3.Error as error:
        print(f"Error in statement {number}: {error}\n{statement}", file=sys.stderr)
        sys.exit(1)
    if cursor.description:
        table(cursor)
    else:
        first = " ".join(COMMENTS.sub("", statement).split()[:3])
        rows = f" ({cursor.rowcount} row{'s' if cursor.rowcount != 1 else ''})" if cursor.rowcount >= 0 else ""
        print(f"OK: {first}{rows}")


buffer, number = "", 0
for line in text.splitlines(keepends=True):
    buffer += line
    if sqlite3.complete_statement(buffer):
        if COMMENTS.sub("", buffer).strip().rstrip(";").strip():
            number += 1
            run(buffer.strip(), number)
        buffer = ""
if COMMENTS.sub("", buffer).strip():
    run(buffer.strip() + ";", number + 1)
db.commit()
