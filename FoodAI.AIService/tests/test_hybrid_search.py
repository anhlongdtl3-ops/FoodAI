import unittest
from unittest.mock import patch

from app.database.places_repository import PlaceAddressLookup
from app.services.hybrid_search import (
    HybridSearchService,
    _category_matches_place_type,
    has_confirmed_area,
    parse_hybrid_query,
)
from app.services.semantic_search import SemanticPlaceMatch, SemanticSearchResult


class FakeSemanticSearchService:
    def __init__(self, ranked_places: list[SemanticPlaceMatch]) -> None:
        self.ranked_places = ranked_places
        self.search_calls: list[tuple[str, int]] = []
        self.place_id_search_calls: list[tuple[str, list[int], int]] = []

    def search(self, query: str, top_k: int = 5) -> SemanticSearchResult:
        self.search_calls.append((query, top_k))
        return SemanticSearchResult(
            results=self.ranked_places[:top_k],
            search_time_ms=1.0,
        )

    def search_for_place_ids(
        self,
        query: str,
        place_ids: list[int],
        top_k: int = 5,
    ) -> SemanticSearchResult:
        self.place_id_search_calls.append((query, place_ids, top_k))
        allowed_ids = set(place_ids)
        results = [
            place
            for place in self.ranked_places
            if place.id in allowed_ids
        ][:top_k]
        return SemanticSearchResult(results=results, search_time_ms=1.0)


def make_place(
    place_id: int,
    category: str | None,
    *,
    name: str | None = None,
    address: str | None = None,
) -> SemanticPlaceMatch:
    return SemanticPlaceMatch(
        id=place_id,
        place_id=f"place-{place_id}",
        name=name or f"Place {place_id}",
        address=address or f"Address {place_id}",
        category=category,
        latitude=None,
        longitude=None,
        opening_hours=None,
        distance=float(place_id),
    )


class HybridSearchPlaceTypeTests(unittest.TestCase):
    def test_restaurant_search_keeps_only_explicit_restaurant_categories(self) -> None:
        restaurant = make_place(1, "catering, catering.restaurant")
        balcony = make_place(
            2,
            "catering, catering.cafe",
            name="The Balcony",
        )
        missing_category = make_place(3, None)
        unknown_category = make_place(4, "building, commercial.food_and_drink")
        restaurant_subtype = make_place(
            5,
            "catering, catering.restaurant.italian",
        )
        semantic = FakeSemanticSearchService(
            [
                restaurant,
                balcony,
                missing_category,
                unknown_category,
                restaurant_subtype,
            ]
        )

        result = HybridSearchService(semantic).search("Gợi ý nhà hàng", top_k=5)

        self.assertEqual(
            [place.id for place in result.results],
            [restaurant.id, restaurant_subtype.id],
        )
        self.assertNotIn(balcony, result.results)
        self.assertEqual(semantic.search_calls, [("Gợi ý nhà hàng", 25)])
        self.assertEqual(result.semantic_candidates, 5)

    def test_ambiguous_restaurant_and_cafe_category_is_excluded(self) -> None:
        self.assertFalse(
            _category_matches_place_type(
                "catering, catering.restaurant, catering.cafe",
                "restaurant",
            )
        )
        self.assertFalse(
            _category_matches_place_type(
                "catering, catering.restaurant, catering.cafe",
                "cafe",
            )
        )

    def test_cafe_search_keeps_cafes_and_excludes_restaurants(self) -> None:
        cafe = make_place(1, "catering, catering.cafe.coffee_shop")
        restaurant = make_place(2, "catering, catering.restaurant")
        semantic = FakeSemanticSearchService([cafe, restaurant])

        result = HybridSearchService(semantic).search("Gợi ý quán cà phê")

        self.assertEqual([place.id for place in result.results], [cafe.id])
        self.assertEqual(semantic.search_calls, [("Gợi ý quán cà phê", 25)])

    def test_ice_cream_craving_uses_category_without_making_it_place_type(self) -> None:
        ice_cream_shop = make_place(1, "catering, catering.ice_cream")
        cafe = make_place(2, "catering, catering.cafe")
        semantic = FakeSemanticSearchService([ice_cream_shop, cafe])

        parsed = parse_hybrid_query(
            "Tìm 5 địa điểm phù hợp với kem ở Cầu Giấy"
        )
        address_lookup = PlaceAddressLookup(
            addresses_by_id={
                1: "Tiệm kem, Cầu Giấy",
                2: "Café, Cầu Giấy",
            },
            mention_count=2,
        )
        with patch(
            "app.services.hybrid_search.find_places_by_address_fragment",
            return_value=address_lookup,
        ):
            result = HybridSearchService(semantic).search(
                "Tìm 5 địa điểm phù hợp với kem ở Cầu Giấy"
            )

        self.assertEqual(parsed.food_item, "kem")
        self.assertIsNone(parsed.place_type)
        self.assertEqual(parsed.category_filter, "catering.ice_cream")
        self.assertEqual(parsed.area, "Cầu Giấy")
        self.assertEqual([place.id for place in result.results], [1])
        self.assertEqual(
            semantic.place_id_search_calls,
            [("Tìm 5 địa điểm phù hợp với kem", [1, 2], 25)],
        )

    def test_confirmed_area_requires_address_matches_from_sql_lookup(self) -> None:
        with patch(
            "app.services.hybrid_search.find_places_by_address_fragment",
            return_value=PlaceAddressLookup(
                addresses_by_id={1: "Phường Cầu Giấy, Hà Nội"},
                mention_count=1,
            ),
        ) as lookup:
            self.assertTrue(has_confirmed_area("Cầu Giấy"))

        lookup.assert_called_once_with("Cầu Giấy")

        with patch(
            "app.services.hybrid_search.find_places_by_address_fragment",
            return_value=PlaceAddressLookup(
                addresses_by_id={},
                mention_count=1,
            ),
        ):
            self.assertFalse(has_confirmed_area("Địa danh chưa có"))

    def test_food_items_use_only_categories_present_in_index_taxonomy(self) -> None:
        cases = (
            ("kem", "catering.ice_cream"),
            ("trà sữa", "catering.cafe.bubble_tea"),
            ("cà phê", "catering.cafe.coffee"),
            (
                "pizza",
                "catering.fast_food.pizza,catering.restaurant.pizza",
            ),
        )
        for food_item, expected_category_filter in cases:
            with self.subTest(food_item=food_item):
                parsed = parse_hybrid_query(f"Tìm địa điểm {food_item}")

                self.assertEqual(parsed.food_item, food_item)
                self.assertEqual(
                    parsed.category_filter,
                    expected_category_filter,
                )

        kem_query = parse_hybrid_query(
            "Tìm 5 địa điểm phù hợp với kem ở Cầu Giấy"
        )
        self.assertIsNone(kem_query.place_type)
        self.assertEqual(kem_query.food_item, "kem")
        self.assertEqual(kem_query.category_filter, "catering.ice_cream")

        for food_item in ("bún", "phở", "lẩu"):
            with self.subTest(food_item=food_item):
                parsed = parse_hybrid_query(f"Tìm địa điểm {food_item}")

                self.assertEqual(parsed.food_item, food_item)
                self.assertIsNone(parsed.category_filter)

    def test_food_place_uses_observed_catering_taxonomies(self) -> None:
        for category in (
            "catering, catering.restaurant",
            "catering, catering.cafe",
            "catering, catering.fast_food",
            "catering, catering.bar",
            "catering, catering.food_court",
            "catering, catering.ice_cream",
            "catering, catering.pub",
        ):
            with self.subTest(category=category):
                self.assertTrue(
                    _category_matches_place_type(category, "food_place")
                )

        self.assertFalse(_category_matches_place_type("catering", "food_place"))
        self.assertFalse(
            _category_matches_place_type(
                "commercial.food_and_drink",
                "food_place",
            )
        )

    def test_filtered_results_preserve_semantic_order_and_fill_top_five(self) -> None:
        ranked = [
            make_place(1, "catering.restaurant"),
            make_place(2, "catering.cafe"),
            make_place(3, "catering.restaurant.vietnamese"),
            make_place(4, None),
            make_place(5, "catering.fast_food"),
            make_place(6, "catering.restaurant"),
            make_place(7, "building"),
            make_place(8, "catering.restaurant.italian"),
            make_place(9, "catering.restaurant"),
        ]
        semantic = FakeSemanticSearchService(ranked)

        result = HybridSearchService(semantic).search("Tìm nhà hàng")

        self.assertEqual(
            [place.id for place in result.results],
            [1, 3, 6, 8, 9],
        )
        self.assertEqual(semantic.search_calls[0][1], 25)

    def test_returns_three_matches_without_filling_with_other_types(self) -> None:
        ranked = [
            make_place(1, "catering.restaurant"),
            make_place(2, "catering.cafe"),
            make_place(3, "catering.restaurant"),
            make_place(4, "catering"),
            make_place(5, "catering.restaurant.vietnamese"),
        ]
        semantic = FakeSemanticSearchService(ranked)

        result = HybridSearchService(semantic).search("Tìm nhà hàng")

        self.assertEqual([place.id for place in result.results], [1, 3, 5])

    def test_untyped_search_keeps_legacy_query_limit_and_results(self) -> None:
        ranked = [
            make_place(1, "catering.cafe"),
            make_place(2, None),
            make_place(3, "building"),
            make_place(4, "catering.restaurant"),
            make_place(5, "catering.fast_food"),
            make_place(6, "catering.restaurant"),
        ]
        semantic = FakeSemanticSearchService(ranked)

        result = HybridSearchService(semantic).search("Tìm địa điểm")

        self.assertEqual(
            [place.id for place in result.results],
            [1, 2, 3, 4, 5],
        )
        self.assertEqual(semantic.search_calls, [("Tìm địa điểm", 5)])

    def test_area_restriction_remains_applied_before_type_filtering(self) -> None:
        restaurant_in_area = make_place(
            1,
            "catering.restaurant",
            address="Old address 1",
        )
        cafe_in_area = make_place(
            2,
            "catering.cafe",
            address="Old cafe address",
        )
        restaurant_outside_area = make_place(3, "catering.restaurant")
        semantic = FakeSemanticSearchService(
            [restaurant_in_area, cafe_in_area, restaurant_outside_area]
        )
        address_lookup = PlaceAddressLookup(
            addresses_by_id={
                1: "Restaurant 1, Hà Nội",
                2: "Cafe, Hà Nội",
            },
            mention_count=2,
        )

        with patch(
            "app.services.hybrid_search.find_places_by_address_fragment",
            return_value=address_lookup,
        ):
            result = HybridSearchService(semantic).search(
                "Gợi ý nhà hàng ở Hà Nội"
            )

        self.assertEqual([place.id for place in result.results], [1])
        self.assertEqual(result.results[0].address, "Restaurant 1, Hà Nội")
        self.assertEqual(result.detected_area, "Hà Nội")
        self.assertEqual(result.sql_address_matches, 2)
        self.assertEqual(
            semantic.place_id_search_calls,
            [("Gợi ý nhà hàng", [1, 2], 25)],
        )

    def test_no_matching_category_returns_empty_results(self) -> None:
        semantic = FakeSemanticSearchService(
            [make_place(1, "catering.cafe"), make_place(2, None)]
        )

        result = HybridSearchService(semantic).search("Tìm nhà hàng")

        self.assertEqual(result.results, [])
        self.assertEqual(result.place_type, "restaurant")
        self.assertEqual(result.semantic_candidates, 2)


class HybridSearchAreaParsingTests(unittest.TestCase):
    def test_explicit_areas_and_place_types_are_parsed(self) -> None:
        cases = (
            ("tìm nhà hàng ở Hà Nội", "Hà Nội", "restaurant"),
            ("tìm quán cafe ở Ba Đình", "Ba Đình", "cafe"),
            ("tìm quán cafe gần Hồ Gươm", "Hồ Gươm", "cafe"),
        )

        for query, expected_area, expected_place_type in cases:
            with self.subTest(query=query):
                parsed = parse_hybrid_query(query)

                self.assertEqual(parsed.area, expected_area)
                self.assertEqual(parsed.place_type, expected_place_type)

    def test_relative_locations_are_not_parsed_as_areas(self) -> None:
        queries = (
            "tìm quán cafe gần đây được k",
            "tìm quán cafe quanh đây",
            "tìm quán cafe gần chỗ tôi",
            "tìm quán cafe gần tôi",
            "tìm quán cafe gần mình",
            "tìm quán cafe gần vị trí hiện tại",
            "tìm quán cafe ở gần đây",
        )

        for query in queries:
            with self.subTest(query=query):
                parsed = parse_hybrid_query(query)

                self.assertIsNone(parsed.area)
                self.assertEqual(parsed.place_type, "cafe")
                self.assertNotIn("đây được k", parsed.semantic_query)

    def test_requested_count_defaults_and_parses_numeric_and_word_counts(self) -> None:
        cases = (
            ("Tìm 1 quán cafe ở Cầu Giấy", 1),
            ("Cho tôi 3 nhà hàng ở Hà Nội", 3),
            ("Tìm 5 quán ăn ngon", 5),
            ("Gợi ý quán cafe ở Ba Đình", 5),
            ("Tìm một quán ăn ở Hà Nội", 1),
            ("Tìm hai quán cafe", 2),
            ("Tìm ba nhà hàng", 3),
            ("Tìm tất cả quán cafe ở Hà Nội", 50),
        )

        for query, expected_count in cases:
            with self.subTest(query=query):
                self.assertEqual(
                    parse_hybrid_query(query).requested_count,
                    expected_count,
                )

    def test_requested_count_is_bounded_and_ignores_address_numbers(self) -> None:
        self.assertEqual(
            parse_hybrid_query("Tìm 0 quán cafe").requested_count,
            1,
        )
        self.assertEqual(
            parse_hybrid_query("Tìm -2 quán cafe").requested_count,
            1,
        )
        self.assertEqual(
            parse_hybrid_query("Tìm 100 quán cafe").requested_count,
            50,
        )
        self.assertEqual(
            parse_hybrid_query(
                "Tìm quán cafe ở số 12 Đường Cầu Giấy, Hà Nội 100000"
            ).requested_count,
            5,
        )

    def test_ranking_criterion_is_parsed_independently(self) -> None:
        cases = (
            (
                "cho mình 1 quán ngon nhất ở cầu giấy",
                "cầu giấy",
                None,
                1,
                "taste",
            ),
            (
                "cho mình 1 quán cafe ngon nhất ở cầu giấy",
                "cầu giấy",
                "cafe",
                1,
                "taste",
            ),
            (
                "tìm 3 nhà hàng tốt nhất ở Hà Nội",
                "Hà Nội",
                "restaurant",
                3,
                "quality",
            ),
            (
                "tìm quán cafe được đánh giá cao nhất ở Cầu Giấy",
                "Cầu Giấy",
                "cafe",
                5,
                "rating",
            ),
            (
                "tìm quán cafe nổi tiếng nhất ở Cầu Giấy",
                "Cầu Giấy",
                "cafe",
                5,
                "popularity",
            ),
            (
                "tìm quán cafe được yêu thích nhất ở Cầu Giấy",
                "Cầu Giấy",
                "cafe",
                5,
                "popularity",
            ),
            (
                "tìm quán cafe nhiều người đánh giá tốt ở Cầu Giấy",
                "Cầu Giấy",
                "cafe",
                5,
                "rating",
            ),
            (
                "tìm quán cafe đáng thử nhất ở Cầu Giấy",
                "Cầu Giấy",
                "cafe",
                5,
                "worth_trying",
            ),
            (
                "tìm quán cafe chất lượng nhất ở Cầu Giấy",
                "Cầu Giấy",
                "cafe",
                5,
                "quality",
            ),
        )

        for (
            query,
            expected_area,
            expected_type,
            expected_count,
            expected_criterion,
        ) in cases:
            with self.subTest(query=query):
                parsed = parse_hybrid_query(query)

                self.assertEqual(parsed.place_type, expected_type)
                self.assertEqual(parsed.area, expected_area)
                self.assertEqual(parsed.requested_count, expected_count)
                self.assertEqual(
                    parsed.ranking_criterion,
                    expected_criterion,
                )


class HybridSearchRequestedCountTests(unittest.TestCase):
    def test_overfetches_before_filtering_and_applies_requested_count_last(self) -> None:
        restaurant = make_place(1, "catering.restaurant")
        missing_category = make_place(2, None)
        first_cafe = make_place(3, "catering.cafe")
        second_cafe = make_place(4, "catering.cafe")
        third_cafe = make_place(5, "catering.cafe")
        ranked = [
            restaurant,
            missing_category,
            first_cafe,
            second_cafe,
            third_cafe,
        ]
        semantic = FakeSemanticSearchService(ranked)
        address_lookup = PlaceAddressLookup(
            addresses_by_id={place.id: f"{place.name}, Cầu Giấy" for place in ranked},
            mention_count=len(ranked),
        )

        with patch(
            "app.services.hybrid_search.find_places_by_address_fragment",
            return_value=address_lookup,
        ):
            result = HybridSearchService(semantic).search(
                "cho tôi 1 quán cafe ngon ở Cầu Giấy"
            )

        self.assertEqual([place.id for place in result.results], [first_cafe.id])
        self.assertEqual(
            semantic.place_id_search_calls,
            [("cho tôi 1 quán cafe ngon", [1, 2, 3, 4, 5], 5)],
        )

    def test_shortage_returns_only_matching_results_in_rank_order(self) -> None:
        first_cafe = make_place(1, "catering.cafe")
        restaurant = make_place(2, "catering.restaurant")
        second_cafe = make_place(3, "catering.cafe")
        missing_category = make_place(4, None)
        semantic = FakeSemanticSearchService(
            [first_cafe, restaurant, second_cafe, missing_category]
        )

        result = HybridSearchService(semantic).search("Tìm 5 quán cafe")

        self.assertEqual(
            [place.id for place in result.results],
            [first_cafe.id, second_cafe.id],
        )
        self.assertEqual(semantic.search_calls, [("Tìm 5 quán cafe", 25)])

    def test_no_matching_category_returns_no_results_for_requested_count(self) -> None:
        semantic = FakeSemanticSearchService(
            [make_place(1, "catering.restaurant"), make_place(2, None)]
        )

        result = HybridSearchService(semantic).search("Tìm 1 quán cafe")

        self.assertEqual(result.results, [])
        self.assertEqual(result.place_type, "cafe")
        self.assertEqual(semantic.search_calls, [("Tìm 1 quán cafe", 5)])


if __name__ == "__main__":
    unittest.main()
