import tempfile
import unittest
from pathlib import Path

from bot import OrderDatabase, _resolve_database_path


class DatabaseSettingsTests(unittest.TestCase):
    def test_default_database_path_is_independent_of_launch_directory(self) -> None:
        expected = Path(__file__).resolve().parents[1] / "data" / "orders.sqlite3"

        self.assertEqual(_resolve_database_path(None), expected)

    def test_relative_database_path_is_resolved_from_bot_directory(self) -> None:
        expected = Path(__file__).resolve().parents[1] / "custom.sqlite3"

        self.assertEqual(_resolve_database_path("custom.sqlite3"), expected)

    def test_void_and_vouch_channels_are_stored_independently(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = OrderDatabase(Path(directory) / "orders.sqlite3")
            database.initialize()

            database.set_vouch_channel(guild_id=1, channel_id=10)
            database.set_voided_channel(guild_id=1, channel_id=20)

            self.assertEqual(database.get_vouch_channel(guild_id=1), 10)
            self.assertEqual(database.get_voided_channel(guild_id=1), 20)


if __name__ == "__main__":
    unittest.main()
