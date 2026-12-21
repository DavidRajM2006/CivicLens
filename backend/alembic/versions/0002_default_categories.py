"""default categories

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# slug, name, asset type, compatibility group, default severity
CATEGORIES = [
    ("pothole", "Pothole", "Road", "road-surface", 3),
    ("road-damage", "Road damage", "Road", "road-surface", 3),
    ("blocked-drain", "Blocked drain", "Drainage", "water-drainage", 4),
    ("waterlogging", "Waterlogging", "Drainage", "water-drainage", 4),
    ("water-leak", "Water supply leak", "Water supply", "water-drainage", 4),
    ("streetlight", "Broken streetlight", "Street lighting", None, 3),
    ("waste", "Waste accumulation", "Waste collection", None, 3),
    ("fallen-tree", "Fallen tree or branch", "Trees", None, 4),
    ("footpath", "Damaged footpath", "Footpath", None, 2),
    ("other", "Other", "Other", None, 2),
]


def upgrade() -> None:
    table = sa.table("categories", *(sa.column(c) for c in (
        "slug", "name", "asset_type", "compat_group", "default_severity", "is_active")))
    op.bulk_insert(table, [
        {"slug": s, "name": n, "asset_type": a, "compat_group": g, "default_severity": d, "is_active": True}
        for s, n, a, g, d in CATEGORIES])


def downgrade() -> None:
    slugs = ", ".join(f"'{c[0]}'" for c in CATEGORIES)
    op.execute(f"DELETE FROM categories WHERE slug IN ({slugs})")
