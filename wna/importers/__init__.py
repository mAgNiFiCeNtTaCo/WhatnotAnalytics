"""The import registry: works out what a dropped file is and hands it to the right importer.

    detect(file_name, data)        -> kind or None
    preview(conn, file_name, data) -> dict (dry run, writes nothing)
    commit(conn, file_name, data)  -> dict with "import_id"

Whatnot files go to whatnot_csv, Google Trends files to trends_csv (imported only when needed, so this module
works even when that one is missing). A file nobody knows is refused with a plain message ("ok": False,
"kind": None), never an exception.
"""
from . import whatnot_csv

WHATNOT_KINDS = tuple(whatnot_csv.KINDS)
TRENDS_KIND = "google_trends"


def _trends():
    try:
        from . import trends_csv
        return trends_csv
    except ImportError:
        return None


def detect(file_name, data):
    kind = whatnot_csv.detect(file_name, data)
    if kind:
        return kind
    trends = _trends()
    if trends is not None:
        try:
            return trends.detect(file_name, data) or None
        except Exception:
            return None
    return None


def kinds():
    """{kind: label} of everything that can be imported right now."""
    out = dict(whatnot_csv.KINDS)
    if _trends() is not None:
        out[TRENDS_KIND] = "Google Trends download"
    return out


def _dispatch(action, conn, file_name, data):
    """One request reads the file as a table ONCE: finding out what it is and previewing (or importing) it share
    that one reading. A file with more rows than whatnot_csv.MAX_ROWS is refused in plain words."""
    table = whatnot_csv.parse(data)
    refusal = None
    if table.kind in WHATNOT_KINDS:
        if not table.too_many:
            return getattr(whatnot_csv, action)(conn, file_name, data, table=table)
        refusal = whatnot_csv._refusal(file_name, table.error)
    else:
        trends = _trends()
        kind = None
        if trends is not None:
            try:
                kind = trends.detect(file_name, data) or None      # looks at the first lines only
            except Exception:
                kind = None
        if kind is not None:
            return getattr(trends, action)(conn, file_name, data)
        refusal = whatnot_csv._refusal(file_name, table.error if table.too_many
                                       else whatnot_csv.why_not(data, table))
    if action == "commit":
        refusal["import_id"] = None
    return refusal


def preview(conn, file_name, data) -> dict:
    return _dispatch("preview", conn, file_name, data)


def commit(conn, file_name, data) -> dict:
    return _dispatch("commit", conn, file_name, data)
