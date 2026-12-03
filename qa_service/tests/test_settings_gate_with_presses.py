from settings_case import ALPHA, GOOD, SettingsCase


class SharedGateTest(SettingsCase):
    def test_a_settings_post_and_a_press_pass_the_same_gate_and_only_settings_is_unframable(self):
        self.sign_in()
        for path, form in (("/settings/secret", {"kind": "app_token", "value": GOOD}), ("/press", {"ticket": "t1", "round": "1"})):
            self.assertEqual(self.client.post(path, ALPHA, form).status, 403, path)                      # no form token
            self.assertEqual(self.client.post(path, ALPHA, dict(form, csrf_token="nope")).status, 403, path)
            self.assertEqual(self.client.post(path, ALPHA, dict(form, csrf_token=self.csrf()),
                                              origin="https://evil.example.test").status, 403, path)
        self.assertEqual(self.client.post("/settings/secret", ALPHA, {"kind": "app_token", "value": GOOD, "csrf_token": self.csrf()}).status, 200)
        self.assertNotEqual(self.client.post("/press", ALPHA, {"ticket": "t1", "round": "1", "csrf_token": self.csrf()}).status, 403)
        self.client.jars[ALPHA].clear()
        self.assertEqual(self.client.post("/press", ALPHA, {"ticket": "t1", "csrf_token": "x"}).status, 403)
        self.sign_in()
        self.assertIn("frame-ancestors 'none'", self.client.get("/settings", ALPHA).header("Content-Security-Policy"))
        self.assertIn("frame-ancestors https://dev.alpha.example.test", self.client.get("/", ALPHA).header("Content-Security-Policy"))
