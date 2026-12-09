import os
from contextlib import contextmanager

import pg8000.dbapi


@contextmanager
def database():
    connection = pg8000.dbapi.connect(
        host=os.getenv("PGHOST", "db"),
        database="beacon",
        user="beacon",
        password=os.environ["POSTGRES_PASSWORD"],
    )
    try:
        yield connection.cursor()
        connection.commit()
    finally:
        connection.close()
