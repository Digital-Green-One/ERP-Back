"""
The program that runs INSIDE the sandbox (standard library only: no pandas, no third-party code). It is written next to
the job's data and started by the sandbox; it never runs in the server's own process.

job = {'mode': 'sql' | 'python', 'sql': str, 'code': str, 'tables': {name: [row dict, ...]}, 'max_rows': int, 'seconds': int}

sql    : the rows are loaded into an in-memory SQLite database and the question is one SELECT. An authorizer allows reading
         and built-in functions only (no ATTACH, PRAGMA, CREATE, INSERT, extensions), a progress handler stops runaway
         queries. The answer is printed as JSON {columns, rows, truncated}.
python : the code runs with `tables` as a variable and prints its answer.

Columns: whole numbers are INTEGER, numbers REAL; a column whose values are all decimal strings with a point ('150.00', how
the API sends amounts) becomes REAL so SUM and ORDER BY work; everything else (ids, codes, phone numbers) stays TEXT.
Nested values (a list of items inside an order) are kept as JSON text.
"""
HARNESS = r'''
import json, re, sqlite3, time

job = json.load(open('/data/job.json'))
tables = job.get('tables', {})
DECIMAL = re.compile(r'^-?\d+\.\d+$')


def flat(v):
    return v if v is None or isinstance(v, (int, float, str)) else json.dumps(v, ensure_ascii=False, default=str)


def column_type(values):
    present = [v for v in values if v is not None]
    if not present:
        return 'TEXT'
    if all(isinstance(v, (int, bool)) for v in present):
        return 'INTEGER'
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present):
        return 'REAL'
    if all(isinstance(v, (int, float)) or (isinstance(v, str) and DECIMAL.match(v)) for v in present):
        return 'REAL'
    return 'TEXT'


def convert(value, kind):
    return float(value) if kind == 'REAL' and value is not None else value


if job['mode'] == 'sql':
    db = sqlite3.connect(':memory:')
    for name, rows in tables.items():
        columns = []
        for row in rows:
            for key in row:
                if key not in columns:
                    columns.append(key)
        columns = columns or ['_empty']
        data = [[flat(r.get(c)) for c in columns] for r in rows]
        kinds = [column_type([row[i] for row in data]) for i in range(len(columns))]
        db.execute('CREATE TABLE "%s" (%s)' % (name, ', '.join('"%s" %s' % (c.replace('"', ''), k) for c, k in zip(columns, kinds))))
        db.executemany('INSERT INTO "%s" VALUES (%s)' % (name, ', '.join('?' * len(columns))),
                       [[convert(v, k) for v, k in zip(row, kinds)] for row in data])
    db.commit()

    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
    db.set_authorizer(lambda action, a, b, c, d: sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY)
    started = time.monotonic()
    db.set_progress_handler(lambda: 1 if time.monotonic() - started > job.get('seconds', 8) else 0, 10000)
    cursor = db.execute(job['sql'])
    limit = int(job.get('max_rows', 200))
    fetched = cursor.fetchmany(limit + 1)
    print(json.dumps({'columns': [d[0] for d in cursor.description or []], 'rows': fetched[:limit],
                      'truncated': len(fetched) > limit}, ensure_ascii=False, default=str))
else:
    exec(compile(job['code'], '<analysis>', 'exec'), {'tables': tables, '__name__': '__sandbox__'})
'''
