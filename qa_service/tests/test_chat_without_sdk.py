"""The Anthropic SDK is the real side's alone: the service starts, draws and answers the chat with the fake, and parses on Python 3.9,
with the SDK absent. Only qa/model_http.py imports it, and only inside its calls."""
import ast
import os
import subprocess
import sys
import textwrap
import unittest

import helpers  # noqa: F401

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QA = os.path.join(HERE, "qa")


def sources():
    for folder, _, files in os.walk(QA):
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(folder, name)


def imports_of(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name
        elif isinstance(node, ast.ImportFrom):
            yield node, node.module or ""


class OnlyTheRealSideImportsTheSdkTest(unittest.TestCase):
    def test_no_module_but_the_real_side_imports_anthropic_and_it_only_inside_a_function(self):
        for path in sources():
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            top = {id(node) for node in tree.body}
            for node, name in imports_of(tree):
                if name.split(".")[0] not in ("anthropic", "httpx2", "httpcore2"):
                    continue
                self.assertEqual(os.path.relpath(path, HERE), os.path.join("qa", "model_http.py"), name)
                self.assertNotIn(id(node), top, "%s imports %s at the top of the module" % (path, name))

    def test_no_test_but_the_real_sides_imports_the_sdk(self):
        tests = os.path.join(HERE, "tests")
        for name in os.listdir(tests):
            if not name.endswith(".py") or name == "test_model_http.py":
                continue
            with open(os.path.join(tests, name), encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for _, module in imports_of(tree):
                self.assertNotIn(module.split(".")[0], ("anthropic", "httpx2"), name)

    def test_every_module_parses_as_python_3_9(self):
        for path in sources():
            with open(path, encoding="utf-8") as handle:
                ast.parse(handle.read(), filename=path, feature_version=(3, 9))


class StartsAndChatsWithoutTheSdkTest(unittest.TestCase):
    def test_the_service_imports_and_a_chat_is_answered_by_the_fake_with_the_sdk_blocked(self):
        script = textwrap.dedent("""
            import importlib.abc, sys
            class Block(importlib.abc.MetaPathFinder):
                def find_spec(self, name, path=None, target=None):
                    if name.split(".")[0] in ("anthropic", "httpx2", "httpcore2"):
                        raise ImportError("blocked for this test: " + name)
                    return None
            sys.meta_path.insert(0, Block())
            sys.path.insert(0, sys.argv[1])
            sys.path.insert(0, sys.argv[2])
            import unittest
            import test_chat
            suite = unittest.TestLoader().loadTestsFromTestCase(test_chat.AnswerTest)
            result = unittest.TextTestRunner(stream=open("/dev/null", "w")).run(suite)
            assert result.wasSuccessful(), (result.failures, result.errors)
            assert not any(name.split(".")[0] in ("anthropic", "httpx2") for name in sys.modules), "the SDK was loaded"
            import qa.services, qa.cli, qa.wsgi
            from qa.model_http import AnthropicModel
            from qa import model
            pieces = list(AnthropicModel("fake-key-not-used-000000", ()).stream(model.Request("a", "b", ({"role": "user", "content": "c"},)), 5))
            assert pieces == [model.end(model.FAILED)], pieces
            assert not AnthropicModel("fake-key-not-used-000000", ()).try_key().ok
            print("ran", result.testsRun)
        """)
        done = subprocess.run([sys.executable, "-c", script, HERE, os.path.join(HERE, "tests")], capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        self.assertIn("ran ", done.stdout)


if __name__ == "__main__":
    unittest.main()
