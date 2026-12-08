"""Tasks of the ECS worker example.

A worker can be stopped at any time (deployments, scale in, Spot interruptions):
a task that does not finish within the shutdown budget runs again from the start
in another worker. Write tasks so that running them twice is harmless.
"""

from celery_app import app

# Stand-ins for your database: what was already done survives a restart there
SENT_INVOICES: set[int] = set()
REPORT_PROGRESS: dict[str, int] = {}
REPORTS: dict[str, list[int]] = {}


@app.task(name="tasks.send_invoice")
def send_invoice(invoice_id: int) -> str:
    """Short task, idempotent with a key: a second delivery sends nothing."""
    if invoice_id in SENT_INVOICES:
        return "already sent"
    # ... send it ...
    SENT_INVOICES.add(invoice_id)
    return "sent"


@app.task(name="tasks.rebuild_report", bind=True)
def rebuild_report(self, report_id: str, rows: int, chunk: int = 1000) -> int:
    """Long task that resumes: it records its progress after each chunk.

    If the worker is stopped halfway, the message comes back to the queue and
    the next worker continues from the last chunk recorded.
    """
    done = REPORT_PROGRESS.get(report_id, 0)
    lines = REPORTS.setdefault(report_id, [])
    while done < rows:
        end = min(done + chunk, rows)
        lines.extend(range(done, end))  # ... the real work on this chunk ...
        done = end
        REPORT_PROGRESS[report_id] = done  # commit it with the chunk
    return len(lines)
