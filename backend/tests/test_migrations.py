from alembic import command


def test_models_match_migrations(database, alembic_config):
    command.check(alembic_config)


def test_downgrade_and_upgrade(database, alembic_config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
