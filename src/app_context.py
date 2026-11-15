from src.database import Database


class AppContext:
    def __init__(self, database: Database):
        self.database: Database = database