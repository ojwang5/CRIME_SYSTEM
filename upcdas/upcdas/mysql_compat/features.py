"""MySQL backend features override to allow older MariaDB versions."""
from django.db.backends.mysql.features import DatabaseFeatures


class MariaDBCompatFeatures(DatabaseFeatures):
    """
    Extend Django's MySQL features to accept MariaDB 10.4+.

    Django's default minimum_database_version for MariaDB is (10, 11).
    XAMPP ships MariaDB 10.4, which this project targets. We lower the
    minimum to (10, 4) so the database connection passes Django's checks.
    """

    @property
    def minimum_database_version(self):
        if self.connection.mysql_is_mariadb:
            return (10, 4)
        return (8, 4)

    @property
    def can_return_columns_from_insert(self):
        # MariaDB only gained INSERT ... RETURNING in 10.5. XAMPP ships
        # 10.4, so Django must fall back to reading the inserted row back.
        if self.connection.mysql_is_mariadb:
            return self.connection.mysql_version >= (10, 5)
        return super().can_return_columns_from_insert
