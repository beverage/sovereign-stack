"""Export: a workspace as a zip of its journal, its Relate store and the graph in Cypher."""
from __future__ import annotations

import http.client
import io
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
import unittest.mock
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import relate

import export
import serve

RELATE = shutil.which("relate")


def count(store: Path, statement: str) -> int:
    conn = relate.connect(str(store), read_only=True)
    try:
        return conn.execute(statement).fetchall()[0]["n"]
    finally:
        conn.close()


def load(cypher: str, into: Path) -> None:
    """Run a script of statements into a new store, as `cypher-shell -f` would into Neo4j."""
    done = subprocess.run([RELATE, "query", "-d", str(into)], input=cypher, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise AssertionError(done.stderr[-2000:])


class Literals(unittest.TestCase):
    def test_values_become_cypher(self) -> None:
        self.assertEqual(export.literal("O'Brien\\n\n"), "'O\\'Brien\\\\n\\n'")
        self.assertEqual(export.literal([1, 2.5, True, None]), "[1, 2.5, true, null]")
        self.assertEqual(export.name("USES"), "USES")
        self.assertEqual(export.name("odd key"), "`odd key`")
        self.assertEqual(export.props({"b": 1, "a": "x", "gone": None}), "{a: 'x', b: 1}")


class WithoutTheCommand(unittest.TestCase):
    def test_a_clone_with_only_the_python_package_still_exports_the_store(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        store = tmp / "w.live"
        conn = relate.connect(str(store))
        conn.execute("CREATE (:Repo {name: 'shop'})-[:HAS_FILE]->(:File {key: 'shop:a.py', tags: ['x', 'y']})"
                     "-[:IMPORTS {line: 3}]->(:Package {key: 'pypi:requests'})")
        conn.commit()
        conn.close()
        (tmp / "journal.jsonl").write_text('{"move": "lead"}\n')
        with unittest.mock.patch.object(export, "relate_command", return_value=None):
            name, body = export.bundle(tmp, {"id": "abc", "title": "Shop"}, store)
        z = zipfile.ZipFile(io.BytesIO(body))
        copy = tmp / "copy.rl"
        copy.write_bytes(z.read("shop-abc/shop.rl"))
        self.assertEqual(count(copy, "MATCH (n) RETURN count(n) AS n"), 3)  # the whole store, packages too
        self.assertEqual(count(copy, "MATCH (:File {tags: ['x', 'y']})-[:IMPORTS {line: 3}]->(:Package) RETURN count(*) AS n"), 1)
        self.assertIn("graph.cypher holds 1 of them", z.read("shop-abc/README.txt").decode())  # the repository: no package, no file reaching nothing


@unittest.skipUnless(RELATE, "needs the relate command")
class RoundTrip(unittest.TestCase):
    def test_the_cypher_loads_back_into_the_same_graph(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        store = tmp / "made.rl"
        conn = relate.connect(str(store))
        conn.execute("CREATE (r:Repo {name: 'shop'})-[:HAS_FILE]->(f:File {key: 'shop:app.py', path: 'app.py'})"
                     "-[:USES {via: 'import'}]->(s:Service {name: \"O'Brien's API\", regions: ['eu-west-3', 'us-east-1'], "
                     "hosted: true, weight: 0.5})-[:OPERATED_BY]->(o:Org {name: 'Example, Inc.', note: 'two\nlines'}),"
                     "(f)-[:IMPORTS]->(:Package {key: 'pypi:requests'}), (r)-[:HAS_FILE]->(:File {key: 'shop:util.py'})")
        conn.commit()
        conn.close()
        text = export.cypher(store, "made")
        self.assertTrue(text.startswith("// made: 4 nodes and 3 relationships"), text[:120])  # no package, no file reaching nothing
        back = tmp / "back.rl"
        load(text, back)
        self.assertEqual(count(back, "MATCH (n) RETURN count(n) AS n"), 4)
        self.assertEqual(count(back, "MATCH ()-[r]->() RETURN count(r) AS n"), 3)
        self.assertEqual(count(back, "MATCH (n:Exported) RETURN count(n) AS n"), 0)  # the loading label is gone
        conn = relate.connect(str(back), read_only=True)
        s = conn.execute("MATCH (:File)-[u:USES]->(s:Service) RETURN s, u").fetchall()[0]
        o = conn.execute("MATCH (o:Org) RETURN o").fetchall()[0]["o"]
        conn.close()
        self.assertEqual(dict(s["s"].properties), {"name": "O'Brien's API", "regions": ["eu-west-3", "us-east-1"], "hosted": True, "weight": 0.5})
        self.assertEqual(dict(s["u"].properties), {"via": "import"})
        self.assertEqual(o.properties["note"], "two\nlines")


@unittest.skipUnless(RELATE, "needs the relate command")
class OverHTTP(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        server = ThreadingHTTPServer(("127.0.0.1", self.port), serve.handler(self.tmp / "no-store.rl", self.port, data=self.tmp))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def ask(self, method: str, path: str, body: str | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        headers = {"Origin": f"http://127.0.0.1:{self.port}"}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body=body, headers=headers)
        res = conn.getresponse()
        out = (res.status, dict(res.getheaders()), res.read())
        conn.close()
        return out

    def test_a_workspace_exports_its_journal_store_and_cypher(self) -> None:
        page = self.ask("POST", "/i", "demo=praxanto")[1]["Location"]
        status, _, body = self.ask("POST", page + "follow", "frontier=zone:praxanto.example")
        self.assertEqual(status, 200, body)
        status, headers, body = self.ask("GET", page + "export")
        self.assertEqual(status, 200, body[:300])
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertIn("attachment", headers["Content-Disposition"])
        z = zipfile.ZipFile(io.BytesIO(body))
        files = {Path(n).name: n for n in z.namelist()}
        rl = [f for f in files if f.endswith(".rl")]
        self.assertEqual((len(files), len(rl)), (4, 1), files)
        self.assertLessEqual({"README.txt", "journal.jsonl", "graph.cypher"}, set(files))
        moves = [json.loads(line) for line in z.read(files["journal.jsonl"]).decode().splitlines() if line.strip()]
        self.assertTrue(any(m.get("move") == "read-zone" for m in moves), moves[-1])
        store = self.tmp / "exported.rl"
        store.write_bytes(z.read(files[rl[0]]))
        nodes = count(store, "MATCH (n) RETURN count(n) AS n")
        self.assertGreater(nodes, 0)
        back = self.tmp / "back.rl"
        load(z.read(files["graph.cypher"]).decode(), back)
        self.assertEqual(count(back, "MATCH (n) RETURN count(n) AS n"), count(store, export.SCOPE.read_text().split("OPTIONAL")[0] + "RETURN count(n) AS n"))
        self.assertIn("graph.cypher", z.read(files["README.txt"]).decode())

    def test_another_workspace_is_not_exported(self) -> None:
        self.assertEqual(self.ask("GET", "/i/000000000000/export")[0], 404)

    def test_the_activity_log_says_what_was_done_and_by_whom_newest_first(self) -> None:
        page = self.ask("POST", "/i", "demo=praxanto")[1]["Location"]
        self.assertEqual(self.ask("POST", page + "follow", "frontier=zone:praxanto.example")[0], 200)
        self.assertEqual(self.ask("GET", page + "export")[0], 200)
        status, _, body = self.ask("GET", page + "activity.json")
        self.assertEqual(status, 200, body[:300])
        events = json.loads(body)["events"]
        self.assertEqual([e["kind"] for e in events], ["export", "move", "start"])
        move = events[1]
        self.assertEqual((move["who"], move["text"], move["ref"]), ("You", "Read the zone praxanto.example", "m1"))
        self.assertTrue(move["at"])  # a move made now is timed, not only dated
        self.assertTrue(any(line.startswith("Why it was on the list:") for line in move["detail"]))
        self.assertEqual(events[0]["who"], "You")

    def test_a_workspace_serves_its_graph_and_says_when_it_has_not_changed(self) -> None:
        page = self.ask("POST", "/i", "demo=praxanto")[1]["Location"]
        self.assertEqual(self.ask("POST", page + "follow", "frontier=zone:praxanto.example")[0], 200)
        status, _, body = self.ask("GET", page + "graph.json")
        self.assertEqual(status, 200, body[:300])
        r = json.loads(body)
        g = r["data"]
        self.assertGreater(len(g["nodes"]), 0)
        self.assertEqual(len({n["id"] for n in g["nodes"]}), len(g["nodes"]))  # one id a node
        self.assertTrue(all(0 <= e["s"] < len(g["nodes"]) and 0 <= e["t"] < len(g["nodes"]) for e in g["edges"]))
        self.assertNotIn("Package", {n["label"] for n in g["nodes"]})  # the scope of graph.cypher
        again = json.loads(self.ask("GET", page + "graph.json?have=" + r["version"])[2])
        self.assertIsNone(again.get("data"))


class MainStore(unittest.TestCase):
    """The store the main page reads: its graph, and Export, with no workspace and no journal."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "stack.rl"
        conn = relate.connect(str(self.store))
        conn.execute("CREATE (r:Repo {name: 'shop'})-[:HAS_FILE]->(:File {key: 'shop:a.py'})-[:USES]->(s:Service {name: 'Mail'}),"
                     " (s)-[:OPERATED_BY]->(:Org {name: 'Postbox'}), (r)-[:IMPORTS]->(:Package {key: 'pypi:requests'})")
        conn.commit()
        conn.close()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        server = ThreadingHTTPServer(("127.0.0.1", self.port), serve.handler(self.store, self.port, data=self.tmp / "investigations"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def get(self, path: str):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        conn.request("GET", path, headers={"Origin": f"http://127.0.0.1:{self.port}"})
        res = conn.getresponse()
        out = (res.status, dict(res.getheaders()), res.read())
        conn.close()
        return out

    def test_the_main_page_links_to_export(self) -> None:
        self.assertIn(b'href="/export"', self.get("/")[2])

    def test_the_main_store_exports_without_a_journal(self) -> None:
        status, headers, body = self.get("/export")
        self.assertEqual(status, 200, body[:300])
        self.assertIn('filename="sovereign-stack.zip"', headers["Content-Disposition"])
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertEqual(sorted(z.namelist()), ["sovereign-stack/README.txt", "sovereign-stack/graph.cypher", "sovereign-stack/sovereign-stack.rl"])
        readme = z.read("sovereign-stack/README.txt").decode()
        self.assertIn("The store holds 5 nodes. graph.cypher holds 4 of them", readme)
        self.assertNotIn("journal.jsonl", readme)
        copy = self.tmp / "copy.rl"
        copy.write_bytes(z.read("sovereign-stack/sovereign-stack.rl"))
        self.assertEqual(count(copy, "MATCH (n) RETURN count(n) AS n"), 5)

    def test_the_graph_feed_names_each_node_and_its_relationships(self) -> None:
        g = json.loads(self.get("/graph.json")[2])["data"]
        self.assertEqual(sorted(n["id"] for n in g["nodes"]), ["File:shop:a.py", "Org:Postbox", "Repo:shop", "Service:Mail"])
        self.assertEqual((g["repos"], g["total"]), (["shop"], 5))
        name = {i: n["id"] for i, n in enumerate(g["nodes"])}
        self.assertIn(("Service:Mail", "OPERATED_BY", "Org:Postbox"), {(name[e["s"]], e["type"], name[e["t"]]) for e in g["edges"]})

    def test_a_node_keeps_its_id_when_the_store_is_written_again(self) -> None:
        copy = self.tmp / "again.rl"
        export.rebuild(self.store, copy)
        self.assertEqual({n["id"] for n in export.graph(self.store)["nodes"]}, {n["id"] for n in export.graph(copy)["nodes"]})


if __name__ == "__main__":
    unittest.main()
