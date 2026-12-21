"""Remove DEMO data and load it again. Real records are untouched.

Usage: python -m scripts.reset_demo           remove and reload
       python -m scripts.reset_demo --clear   remove only, and deactivate the demo accounts
"""
import argparse

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.db import session_factory
from app.models import ImportBatch, IncidentCluster, Report, ReportImage, User
from app.services.audit import audit
from app.services.images import delete_image
from scripts.seed_demo import seed


def clear(db: Session) -> int:
    """Delete demo reports and clusters; their suggestions, links and history go with them."""
    demo = select(Report.id).where(Report.is_demo)
    images = db.scalars(select(ReportImage.stored_name).where(ReportImage.report_id.in_(demo))).all()
    batches = db.scalars(select(Report.import_batch_id).where(
        Report.is_demo, Report.import_batch_id.is_not(None)).distinct()).all()
    db.execute(delete(IncidentCluster).where(IncidentCluster.is_demo))
    removed = db.execute(delete(Report).where(Report.is_demo)).rowcount
    db.execute(delete(ImportBatch).where(
        ImportBatch.id.in_(batches), ~select(Report.id).where(Report.import_batch_id == ImportBatch.id).exists()))
    # The audit log is append-only, so entries about removed demo records stay.
    audit(db, None, "demo.clear", "demo", None, reports=removed)
    db.commit()
    for name in images:
        delete_image(name)
    return removed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--clear", action="store_true", help="do not reload; deactivate demo accounts")
    args = parser.parse_args()
    with session_factory()() as session:
        print(f"Removed {clear(session)} DEMO reports.")
        if args.clear:
            session.execute(update(User).where(User.is_demo).values(is_active=False))
            session.commit()
        else:
            seed(session)
