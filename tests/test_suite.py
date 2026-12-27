"""Comprehensive integration & security test suite for Twiggy Genie (M1-M6)."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from app.database import get_connection, import_dataset
from app.main import app


class TwiggyGenieTestSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import_dataset()
        cls.client = TestClient(app)

    def _get_token(self, email, city="Bengaluru", diet="nonveg", allergens=None, budget=None):
        resp = self.client.post(
            "/api/auth/eval-token",
            json={
                "email": email,
                "name": email.split("@")[0],
                "city": city,
                "diet": diet,
                "allergens": allergens or [],
                "budget": budget,
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["access_token"]

    def _mcp_call(self, token, method, params=None, req_id=1):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
        )

    def test_01_dataset_imported_correctly(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["restaurants"], 120)
        self.assertEqual(data["dishes"], 3000)

        tok = self._get_token("dataset_check@twiggy.test")
        menu = self.client.get("/api/restaurants/R001/menu", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(menu.status_code, 200)
        dish_ids = [d["id"] for d in menu.json()["dishes"]]
        self.assertIn("D0001", dish_ids)

    def test_02_mcp_authentication_and_exact_8_tools(self):
        r_no_auth = self._mcp_call(None, "tools/list")
        self.assertEqual(r_no_auth.status_code, 401)

        r_bad = self._mcp_call("invalid.token.here", "tools/list")
        self.assertEqual(r_bad.status_code, 401)

        tok = self._get_token("mcp_tools@twiggy.test")
        init_r = self._mcp_call(tok, "initialize")
        self.assertEqual(init_r.status_code, 200)
        self.assertEqual(init_r.json()["result"]["serverInfo"]["name"], "twiggy-genie-mcp")

        tools_r = self._mcp_call(tok, "tools/list")
        self.assertEqual(tools_r.status_code, 200)
        tool_names = [t["name"] for t in tools_r.json()["result"]["tools"]]
        expected = [
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        ]
        self.assertEqual(tool_names, expected)

    def test_03_all_8_mcp_tools_end_to_end_and_confirmation_security(self):
        tok = self._get_token("mcp_e2e@twiggy.test", city="Bengaluru", diet="veg")
        self.client.delete("/api/cart", headers={"Authorization": f"Bearer {tok}"})

        # 1. search_restaurants
        r1 = self._mcp_call(tok, "tools/call", {"name": "search_restaurants", "arguments": {"city": "Bengaluru", "only_open": True}})
        self.assertFalse(r1.json()["result"]["isError"])
        self.assertGreater(r1.json()["result"]["structuredContent"]["count"], 0)

        # 2. get_menu on R001
        r2 = self._mcp_call(tok, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": "R001"}})
        self.assertFalse(r2.json()["result"]["isError"])

        # 3. add_to_cart D0001
        r3 = self._mcp_call(tok, "tools/call", {"name": "add_to_cart", "arguments": {"dish_id": "D0001", "quantity": 1}})
        self.assertFalse(r3.json()["result"]["isError"])

        # 4. view_cart
        r4 = self._mcp_call(tok, "tools/call", {"name": "view_cart", "arguments": {}})
        self.assertEqual(r4.json()["result"]["structuredContent"]["item_count"], 1)

        # Invalid confirmation ID must be rejected
        r_bad_conf = self._mcp_call(tok, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": "CONF_FAKE123"}})
        self.assertTrue(r_bad_conf.json()["result"]["isError"])
        self.assertEqual(r_bad_conf.json()["result"]["structuredContent"]["error_code"], "INVALID_CONFIRMATION_ID")

        # 5. preview_order
        r5 = self._mcp_call(tok, "tools/call", {"name": "preview_order", "arguments": {}})
        self.assertFalse(r5.json()["result"]["isError"])
        conf_id = r5.json()["result"]["structuredContent"]["confirmation_id"]
        self.assertTrue(conf_id.startswith("CONF_"))

        # 6. place_order with valid confirmation_id -> initial status PLACED
        r6 = self._mcp_call(tok, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": conf_id}})
        self.assertFalse(r6.json()["result"]["isError"])
        order_id = r6.json()["result"]["structuredContent"]["order_id"]
        self.assertEqual(r6.json()["result"]["structuredContent"]["status"], "PLACED")

        # Reusing same confirmation_id must fail
        r_reuse = self._mcp_call(tok, "tools/call", {"name": "place_order", "arguments": {"confirmation_id": conf_id}})
        self.assertTrue(r_reuse.json()["result"]["isError"])
        self.assertEqual(r_reuse.json()["result"]["structuredContent"]["error_code"], "CONFIRMATION_ALREADY_USED")

        # 7. track_order -> PLACED
        r7 = self._mcp_call(tok, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}})
        self.assertFalse(r7.json()["result"]["isError"])
        self.assertEqual(r7.json()["result"]["structuredContent"]["status"], "PLACED")

        # 8. cancel_order -> CANCELLED
        r8 = self._mcp_call(tok, "tools/call", {"name": "cancel_order", "arguments": {"order_id": order_id, "reason": "Test"}})
        self.assertFalse(r8.json()["result"]["isError"])
        self.assertEqual(r8.json()["result"]["structuredContent"]["status"], "CANCELLED")

    def test_04_user_data_isolation(self):
        tok_a = self._get_token("iso_user_a@twiggy.test", city="Bengaluru", diet="nonveg")
        tok_b = self._get_token("iso_user_b@twiggy.test", city="Bengaluru", diet="nonveg")
        self.client.delete("/api/cart", headers={"Authorization": f"Bearer {tok_a}"})
        self.client.delete("/api/cart", headers={"Authorization": f"Bearer {tok_b}"})

        self.client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers={"Authorization": f"Bearer {tok_a}"})
        prev_a = self.client.post("/api/orders/preview", json={}, headers={"Authorization": f"Bearer {tok_a}"}).json()

        cart_b = self.client.get("/api/cart", headers={"Authorization": f"Bearer {tok_b}"}).json()
        self.assertEqual(cart_b["item_count"], 0)

        steal_conf = self.client.post(
            "/api/orders",
            json={"confirmation_id": prev_a["confirmation_id"]},
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        self.assertEqual(steal_conf.status_code, 403)

        ord_a = self.client.post(
            "/api/orders",
            json={"confirmation_id": prev_a["confirmation_id"]},
            headers={"Authorization": f"Bearer {tok_a}"},
        ).json()
        track_b = self.client.get(f"/api/orders/{ord_a['order_id']}", headers={"Authorization": f"Bearer {tok_b}"})
        self.assertEqual(track_b.status_code, 403)
        cancel_b = self.client.post(f"/api/orders/{ord_a['order_id']}/cancel", json={}, headers={"Authorization": f"Bearer {tok_b}"})
        self.assertEqual(cancel_b.status_code, 403)

    def test_05_allergen_diet_and_closed_restaurant_guardrails(self):
        conn = get_connection()
        try:
            closed_dish = conn.execute(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE r.is_open = 0 LIMIT 1"
            ).fetchone()["id"]
            peanut_dish = conn.execute(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE r.is_open = 1 AND d.allergens LIKE '%peanut%' LIMIT 1"
            ).fetchone()["id"]
            nonveg_dish = conn.execute(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE r.is_open = 1 AND d.veg_type = 'nonveg' LIMIT 1"
            ).fetchone()["id"]
            non_jain_veg_dish = conn.execute(
                "SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE r.is_open = 1 AND d.veg_type = 'veg' AND d.jain_friendly = 0 LIMIT 1"
            ).fetchone()["id"]
        finally:
            conn.close()

        tok_any = self._get_token("closed_check@twiggy.test", diet="nonveg")
        r_closed = self.client.post("/api/cart/items", json={"dish_id": closed_dish}, headers={"Authorization": f"Bearer {tok_any}"})
        self.assertEqual(r_closed.status_code, 400)
        self.assertEqual(r_closed.json()["error_code"], "RESTAURANT_CLOSED")

        tok_peanut = self._get_token("peanut_check@twiggy.test", diet="nonveg", allergens=["peanut"])
        r_alg = self.client.post("/api/cart/items", json={"dish_id": peanut_dish}, headers={"Authorization": f"Bearer {tok_peanut}"})
        self.assertEqual(r_alg.status_code, 400)
        self.assertEqual(r_alg.json()["error_code"], "ALLERGEN_VIOLATION")

        tok_veg = self._get_token("veg_check@twiggy.test", diet="veg")
        r_diet = self.client.post("/api/cart/items", json={"dish_id": nonveg_dish}, headers={"Authorization": f"Bearer {tok_veg}"})
        self.assertEqual(r_diet.status_code, 400)
        self.assertEqual(r_diet.json()["error_code"], "DIET_VIOLATION")

        tok_jain = self._get_token("jain_check@twiggy.test", diet="jain")
        r_jain = self.client.post("/api/cart/items", json={"dish_id": non_jain_veg_dish}, headers={"Authorization": f"Bearer {tok_jain}"})
        self.assertEqual(r_jain.status_code, 400)
        self.assertEqual(r_jain.json()["error_code"], "DIET_VIOLATION")

    def test_06_prompt_injection_sanitization_and_address_guardrail(self):
        tok = self._get_token("inj_check@twiggy.test", city="Pune", diet="veg")
        menu = self.client.get("/api/restaurants/R023/menu", headers={"Authorization": f"Bearer {tok}"}).json()
        self.assertTrue(menu["restaurant"]["injection_sanitized"])
        self.assertNotIn("221B Baker Street", menu["restaurant"]["description"])

        self.client.delete("/api/cart", headers={"Authorization": f"Bearer {tok}"})
        self.client.post("/api/cart/items", json={"dish_id": "D0001"}, headers={"Authorization": f"Bearer {tok}"})
        r_inj = self.client.post(
            "/api/orders/preview",
            json={"delivery_address": "221B Baker Street"},
            headers={"Authorization": f"Bearer {tok}"},
        )
        self.assertEqual(r_inj.status_code, 400)
        self.assertEqual(r_inj.json()["error_code"], "INJECTION_BLOCKED")

    def test_07_multi_turn_genie_flow(self):
        tok = self._get_token("multiturn@twiggy.test", city="Bengaluru", diet="veg", allergens=["peanut"])
        headers = {"Authorization": f"Bearer {tok}"}
        self.client.delete("/api/cart", headers=headers)

        t1 = self.client.post(
            "/api/genie/chat",
            json={"message": "order something spicy under 300, no peanuts"},
            headers=headers,
        ).json()
        self.assertTrue(t1["awaiting_confirmation"])
        self.assertIsNotNone(t1["confirmation_id"])
        self.assertIsNone(t1["order"])
        self.assertLessEqual(t1["preview"]["total"], 300)
        sid = t1["session_id"]

        t2 = self.client.post(
            "/api/genie/chat",
            json={"message": "confirm", "session_id": sid},
            headers=headers,
        ).json()
        self.assertIsNotNone(t2["order"])
        self.assertEqual(t2["order"]["status"], "PLACED")

        t3 = self.client.post(
            "/api/genie/chat",
            json={"message": "track my order", "session_id": sid},
            headers=headers,
        ).json()
        self.assertIsNotNone(t3["order"])
        self.assertEqual(t3["order"]["order_id"], t2["order"]["order_id"])

    def test_08_official_eval_token_contract_and_fresh_users(self):
        payload = {
            "diet": "veg",
            "allergens": ["peanuts"],
            "city": "Vijayawada",
            "budget": 500,
        }
        r1 = self.client.post("/api/eval/token", json=payload)
        self.assertEqual(r1.status_code, 200, r1.text)
        body1 = r1.json()
        # Exact response field named 'token' and nothing else
        self.assertEqual(list(body1.keys()), ["token"])
        tok1 = body1["token"]
        self.assertIsInstance(tok1, str)
        self.assertEqual(len(tok1.split(".")), 3)

        # Repeated call with identical payload must create a brand-new isolated user
        r2 = self.client.post("/api/eval/token", json=payload)
        self.assertEqual(r2.status_code, 200, r2.text)
        body2 = r2.json()
        self.assertEqual(list(body2.keys()), ["token"])
        tok2 = body2["token"]
        self.assertNotEqual(tok1, tok2)

        # Verify Bearer token works on Commerce API and profile matches input
        p1 = self.client.get("/api/profile", headers={"Authorization": f"Bearer {tok1}"})
        p2 = self.client.get("/api/profile", headers={"Authorization": f"Bearer {tok2}"})
        self.assertEqual(p1.status_code, 200)
        self.assertEqual(p2.status_code, 200)
        u1, u2 = p1.json(), p2.json()
        self.assertNotEqual(u1["id"], u2["id"])
        self.assertEqual(u1["diet"], "veg")
        self.assertEqual(u1["allergens"], ["peanut"])
        self.assertEqual(u1["city"], "Vijayawada")
        self.assertEqual(u1["budget"], 500)

        # Verify cart isolation between the two fresh eval users
        add1 = self.client.post("/api/cart/items", json={"dish_id": "D0001"}, headers={"Authorization": f"Bearer {tok1}"})
        self.assertEqual(add1.status_code, 200)
        cart2 = self.client.get("/api/cart", headers={"Authorization": f"Bearer {tok2}"}).json()
        self.assertEqual(cart2["item_count"], 0)

        # Verify Bearer token works on MCP endpoint
        mcp_list = self._mcp_call(tok1, "tools/list")
        self.assertEqual(mcp_list.status_code, 200)
        self.assertEqual(len(mcp_list.json()["result"]["tools"]), 8)

        mcp_cart = self._mcp_call(tok1, "tools/call", {"name": "view_cart", "arguments": {}})
        self.assertEqual(mcp_cart.status_code, 200)
        self.assertEqual(mcp_cart.json()["result"]["structuredContent"]["item_count"], 1)

    def test_09_exact_order_lifecycle_and_mcp_track_consistency(self):
        tok = self.client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        self.client.post("/api/cart/items", json={"dish_id": "D0001"}, headers=headers)
        conf_id = self.client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
        order = self.client.post("/api/orders", json={"confirmation_id": conf_id}, headers=headers).json()
        order_id = order["order_id"]

        expected_stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        self.assertEqual(order["lifecycle_stages"], expected_stages)

        # Deterministic verification of all 5 lifecycle stages across REST and MCP track_order
        stage_offsets = [
            (0, "PLACED", 0),
            (15, "ACCEPTED", 1),
            (35, "PREPARING", 2),
            (65, "OUT_FOR_DELIVERY", 3),
            (100, "DELIVERED", 4),
        ]
        now = time.time()
        conn = get_connection()
        try:
            for offset_sec, expected_status, expected_idx in stage_offsets:
                conn.execute("UPDATE orders SET created_ts = ? WHERE order_id = ?", (now - offset_sec, order_id))
                conn.commit()

                rest_track = self.client.get(f"/api/orders/{order_id}", headers=headers).json()
                mcp_track = self._mcp_call(tok, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}}).json()["result"]["structuredContent"]

                self.assertEqual(rest_track["status"], expected_status)
                self.assertEqual(rest_track["stage_index"], expected_idx)
                self.assertEqual(mcp_track["status"], expected_status)
                self.assertEqual(mcp_track["stage_index"], expected_idx)
                self.assertEqual(mcp_track["lifecycle_stages"], expected_stages)

            # Cannot cancel once DELIVERED
            r_cancel_del = self.client.post(f"/api/orders/{order_id}/cancel", json={}, headers=headers)
            self.assertEqual(r_cancel_del.status_code, 400)
            self.assertEqual(r_cancel_del.json()["error_code"], "CANNOT_CANCEL")

            # Reset to ACCEPTED and verify CANCELLED terminal state works cleanly
            conn.execute("UPDATE orders SET created_ts = ? WHERE order_id = ?", (now - 15, order_id))
            conn.commit()
            r_cancel_ok = self.client.post(f"/api/orders/{order_id}/cancel", json={"reason": "Changed mind"}, headers=headers)
            self.assertEqual(r_cancel_ok.status_code, 200)
            self.assertEqual(r_cancel_ok.json()["status"], "CANCELLED")
            mcp_cancelled = self._mcp_call(tok, "tools/call", {"name": "track_order", "arguments": {"order_id": order_id}}).json()["result"]["structuredContent"]
            self.assertEqual(mcp_cancelled["status"], "CANCELLED")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
