import unittest

from scripts.evaluate_rag import (
    check_answer_place_mentions,
    extract_list_items,
    find_address_claims,
)


class RAGEvaluatorListParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hyphenated_name = "Quán cóc liêu xiêu một câu thơ - B+ cafe"
        self.first_address = (
            "N11A, Phố Trần Đăng Ninh, Phường Cầu Giấy, Hà Nội"
        )
        self.second_name = "Nhà Hàng Casa Espana"
        self.second_address = "6, Phố Trương Công Giai, Phường Cầu Giấy, Hà Nội"
        self.places = [
            {"Name": self.hyphenated_name, "Address": self.first_address},
            {"Name": self.second_name, "Address": self.second_address},
        ]
        self.answer = (
            "Gợi ý địa điểm:\n\n"
            f"- {self.hyphenated_name}\n"
            f"  Địa chỉ: {self.first_address}\n\n"
            f"- {self.second_name}\n"
            f"  Địa chỉ: {self.second_address}"
        )

    def test_hyphenated_place_name_is_preserved_as_one_list_item(self) -> None:
        self.assertEqual(
            extract_list_items(self.answer),
            [self.hyphenated_name, self.second_name],
        )

    def test_hyphen_b_plus_cafe_does_not_create_an_extra_place(self) -> None:
        items = extract_list_items(self.answer)

        self.assertEqual(len(items), 2)
        self.assertNotIn("B+ cafe", items)
        self.assertEqual(check_answer_place_mentions(self.answer, self.places), [])

    def test_multiple_place_names_are_parsed_from_separate_lines(self) -> None:
        self.assertEqual(
            extract_list_items(self.answer),
            [self.hyphenated_name, self.second_name],
        )

    def test_addresses_remain_paired_with_their_listed_places(self) -> None:
        claims = find_address_claims(self.answer, self.places)

        self.assertEqual(
            [claim for claim, _, _ in claims],
            [self.first_address, self.second_address],
        )
        self.assertTrue(all(supported for _, supported, _ in claims))

    def test_supported_bullet_markers_are_recognized_only_at_line_start(self) -> None:
        answer = (
            "Inline text - this is not a bullet\n"
            "  - hyphen bullet\n"
            "* star bullet\n"
            "• dot bullet\n"
            "1. numbered bullet\n"
            "2) numbered parenthesis bullet"
        )

        self.assertEqual(
            extract_list_items(answer),
            [
                "hyphen bullet",
                "star bullet",
                "dot bullet",
                "numbered bullet",
                "numbered parenthesis bullet",
            ],
        )


if __name__ == "__main__":
    unittest.main()
