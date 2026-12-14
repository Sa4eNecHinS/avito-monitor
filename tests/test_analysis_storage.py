import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from avito_monitor.adapters.export import export_candidates
from avito_monitor.adapters.storage import (
    get_listing_evaluation,
    get_product_research,
    init_db,
    save_listing_details,
    save_listing_evaluation,
    save_product_research,
)
from avito_monitor.analysis.models import ListingEvaluation, ProductResearch, ResearchSource
from avito_monitor.config import FilterConfig
from avito_monitor.listings.models import Listing, ListingDetails
from avito_monitor.main import persist_listings


class TemporaryDatabaseTest(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.db = init_db(Path(workspace.name) / "test.db")
        self.addCleanup(self.db.close)


class AnalysisStorageTest(TemporaryDatabaseTest):
    def test_round_trips_and_updates_product_research(self):
        product_key = "cougar-gle-850w"
        self.assertIsNone(get_product_research(self.db, product_key))
        research = ProductResearch(
            product_key=product_key,
            summary="Исследование модели",
            sources=[ResearchSource.model_validate({
                "url": "https://example.test/review",
                "finding": "Результат тестирования",
            })],
        )
        updated = research.model_copy(update={"summary": "Обновлённое исследование"})
        for item in (research, updated):
            with self.db:
                save_product_research(self.db, item)
            self.assertEqual(get_product_research(self.db, product_key), item)


class VersionedExportTest(TemporaryDatabaseTest):
    def setUp(self):
        super().setUp()
        self.listing = Listing(
            id="1",
            title="Объявление",
            url="https://example.test/1",
            price=10000,
            date="2026-01-01",
            is_reserved=False,
            has_delivery=False,
        )
        self.details = ListingDetails(
            price=None,
            description="Первое описание",
            address="Город",
            params={"Мощность": "500 Вт"},
            images=[],
            seller={},
        )
        self.listings = {self.listing.id: self.listing}
        _, self.versions = persist_listings(self.db, self.listings)
        self.save_details(self.details, 1)

    def save_details(self, details, listing_version):
        with self.db:
            save_listing_details(self.db, self.listing.id, listing_version, details, datetime.now(UTC))

    def export(self):
        return export_candidates(
            self.db, self.listings, FilterConfig(min_power_w=500), 10000,
            listing_versions=self.versions,
        )

    def evaluate(self, listing_version, detail_version):
        evaluation = ListingEvaluation(
            listing_id=self.listing.id,
            listing_version=listing_version,
            detail_version=detail_version,
            decision="clarify",
            reason="Уточнить комплектацию",
        )
        with self.db:
            save_listing_evaluation(self.db, evaluation)
        return evaluation

    def test_round_trips_an_evaluation_for_exact_versions(self):
        self.assertIsNone(get_listing_evaluation(self.db, self.listing.id, 1, 1))
        evaluation = self.evaluate(1, 1)
        self.assertEqual(get_listing_evaluation(self.db, self.listing.id, 1, 1), evaluation)
        self.assertIsNone(get_listing_evaluation(self.db, self.listing.id, 2, 1))
        self.assertIsNone(get_listing_evaluation(self.db, self.listing.id, 1, 2))

    def test_excludes_evaluated_versions(self):
        self.assertEqual(len(self.export()), 1)
        self.evaluate(1, 1)
        self.assertEqual(self.export(), [])

    def test_reexports_when_listing_version_changes_even_with_old_details(self):
        self.evaluate(1, 1)
        self.listings[self.listing.id] = self.listing.model_copy(update={"title": "Новый заголовок"})
        _, self.versions = persist_listings(self.db, self.listings)
        [result] = self.export()
        self.assertEqual((result["listing_version"], result["detail_version"]), (2, 1))
        self.assertEqual(result["title"], "Новый заголовок")
        self.assertEqual(result["description"], "Первое описание")

    def test_reexports_when_detail_version_changes(self):
        self.evaluate(1, 1)
        self.save_details(self.details.model_copy(update={"description": "Новое описание"}), 1)
        [result] = self.export()
        self.assertEqual((result["listing_version"], result["detail_version"]), (1, 2))
        self.assertEqual(result["description"], "Новое описание")
        self.evaluate(1, 2)
        self.assertEqual(self.export(), [])

    def test_uses_the_exported_listing_snapshot_even_if_storage_has_a_newer_version(self):
        other = self.listing.model_copy(update={"title": "Из другого запуска"})
        _, other_versions = persist_listings(self.db, {other.id: other})
        self.assertEqual(other_versions[other.id], 2)
        self.evaluate(2, 1)
        [result] = self.export()
        self.assertEqual(result["listing_version"], 1)
        self.assertEqual(result["title"], self.listing.title)

    def test_missing_live_price_still_uses_current_search_data_for_filtering(self):
        self.listings[self.listing.id] = self.listing.model_copy(update={"price": None})
        _, self.versions = persist_listings(self.db, self.listings)
        [result] = export_candidates(
            self.db, self.listings, FilterConfig(min_power_w=500), 9999,
            listing_versions=self.versions,
        )
        self.assertEqual(result["listing_version"], 1)
        self.assertIsNone(result["price"])
