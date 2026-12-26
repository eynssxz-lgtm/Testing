import tempfile
import unittest
from pathlib import Path

from bot import OrderDatabase, _resolve_database_path, render_order


class DatabaseSettingsTests(unittest.TestCase):
    def test_render_order_matches_queue_card_format_and_status(self) -> None:
        rendered = render_order({
            "status": "complete",
            "buyer_id": 42,
            "supported_by_id": 7,
            "item": "Test item",
            "quantity": 2,
            "mop": "GCash",
            "submitted_channel_id": 99,
            "submitted_channel_name": "test-ticket",
        })

        self.assertIn("σrdᧉr quᧉuᧉ", rendered)
        self.assertIn("<#99>", rendered)
        self.assertIn("<@42>", rendered)
        self.assertIn("Test item", rendered)
        self.assertIn("Complete", rendered)
        self.assertIn("<@7>", rendered)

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
