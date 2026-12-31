"""Unit tests for shared mode-agnostic remote pack sync foundation (`arkbattle.remote_packs` & `pack_routes`)."""

from __future__ import annotations

import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from typing import Any
import unittest
from unittest import mock

_ARK_BATTLE_ROOT = Path(__file__).resolve().parents[2]
_SRC_ROOT = _ARK_BATTLE_ROOT / "src"
_TOOLS_ROOT = _ARK_BATTLE_ROOT / "tools"
for _p in (str(_TOOLS_ROOT), str(_SRC_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from arkbattle.packs import LaunchAssembler, PackRegistry, load_pack_file
from arkbattle.remote_packs import (
    DEFAULT_REMOTE_ERROR_MESSAGES,
    PackTrustRequiredError,
    RemotePackSyncClient,
    ReusableThreadingHTTPServer,
    RoomPackSyncHost,
    discover_host_custom_unit_catalog,
    format_remote_net_error,
    inspect_remote_pack_trust,
    proxy_remote_pack_asset,
    rewrite_custom_unit_avatar_urls,
    translate_remote_error,
    validate_asset_key,
)
from map_editor.routes.pack_routes import handle_pack_get, handle_pack_post


class _FakeHandler:
    def __init__(self) -> None:
        self.status: int | None = None
        self.payload: dict[str, Any] | None = None

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        self.status = int(status)
        self.payload = payload


class _FakeState:
    pass


def _iter_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _iter_strings(k)
            yield from _iter_strings(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from _iter_strings(item)


class TestDiscoverHostCustomUnitCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="ark_remote_packs_cat_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_dir, ignore_errors=True))

    def test_discovers_builtin_custom_units_with_avatars_and_zero_local_paths(self) -> None:
        entries, avatar_assets = discover_host_custom_unit_catalog()
        by_id = {e["id"]: e for e in entries}

        self.assertIn("char_krst", by_id)
        self.assertIn("char_custom_ember_cantor", by_id)

        krst = by_id["char_krst"]
        self.assertEqual(krst["char_id"], "char_krst")
        self.assertEqual(krst["pack_id"], "unit.char_krst")
        self.assertIn("mech.disorder_ep", krst["requires"])
        self.assertTrue(krst["is_custom_unit"])
        self.assertGreaterEqual(len(krst["skills"]), 2)
        self.assertTrue(krst["avatar_asset_key"])
        self.assertEqual(validate_asset_key(krst["avatar_asset_key"]), krst["avatar_asset_key"])
        self.assertEqual(krst["avatar_url"], f"/pack-assets/{krst['avatar_asset_key']}")
        self.assertIn(krst["avatar_asset_key"], avatar_assets)
        self.assertTrue(avatar_assets[krst["avatar_asset_key"]].is_file())

        ember = by_id["char_custom_ember_cantor"]
        self.assertEqual(ember["pack_id"], "unit.char_custom_ember_cantor")
        self.assertTrue(ember["avatar_asset_key"])
        self.assertIn(ember["avatar_asset_key"], avatar_assets)

        # Must be strictly JSON-serializable and leak zero local filesystem paths
        dumped = json.dumps(entries, ensure_ascii=False)
        self.assertNotIn(str(_ARK_BATTLE_ROOT), dumped)
        self.assertNotIn("custom_units", dumped)
        self.assertNotIn("assets/ui", dumped)
        for s in _iter_strings(entries):
            self.assertFalse(s.startswith("/Users/"), f"Unexpected absolute path leaked: {s}")
            self.assertFalse(s.startswith("/home/"), f"Unexpected absolute path leaked: {s}")
            self.assertNotIn("\\", s, f"Unexpected Windows path separator leaked: {s}")

        # Verify asset_base_url formatting consistency with extract_bundle_custom_operators
        entries_with_base, _ = discover_host_custom_unit_catalog(asset_base_url="http://127.0.0.1:19101/")
        krst_base = next(e for e in entries_with_base if e["id"] == "char_krst")
        self.assertEqual(
            krst_base["avatar_url"],
            f"http://127.0.0.1:19101/pack-assets/{krst_base['avatar_asset_key']}",
        )

    def test_avatar_fallback_and_traversal_rejection(self) -> None:
        pack_dir = self.tmp_dir / "unit_synth"
        (pack_dir / "assets").mkdir(parents=True)
        avatar_bytes = b"\x89PNG\r\n\x1a\nsynthetic_avatar"
        (pack_dir / "assets" / "avatar.png").write_bytes(avatar_bytes)
        (self.tmp_dir / "outside.png").write_bytes(b"SECRET")

        mf_path = pack_dir / "synth.manifest.json"
        mf_path.write_text(
            json.dumps(
                {
                    "schema": "ark-custom-manifest-v2",
                    "pack": {"id": "unit.char_synth", "name": "合成测试干员", "kind": "unit"},
                    "operators": [
                        {
                            "id": "char_synth",
                            "name": "合成干员",
                            "profession": "CASTER",
                            "rarity": 6,
                            # Traversal attempt must be ignored; sibling assets/avatar.png picked instead
                            "avatar_path": "../outside.png",
                            "skills": [{"id": "sk_1", "name": "测试技能"}],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        reg = PackRegistry(roots=[], auto_discover=False)
        reg.register(load_pack_file(mf_path))

        entries, assets = discover_host_custom_unit_catalog(registry=reg)
        self.assertEqual(len(entries), 1)
        key = entries[0]["avatar_asset_key"]
        self.assertTrue(key)
        expected_sha = hashlib.sha256(avatar_bytes).hexdigest()[:16]
        self.assertTrue(key.startswith(f"{expected_sha}_"))
        self.assertEqual(assets[key].read_bytes(), avatar_bytes)


class TestRoomPackSyncHost(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="ark_room_pack_host_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_dir, ignore_errors=True))
        self.registry = PackRegistry.default()

    def test_empty_sync_still_advertises_custom_units_and_serves_avatars(self) -> None:
        host = RoomPackSyncHost(mode="cooperate", out_dir=self.tmp_dir, registry=self.registry)
        snap = host.sync(explicit_pack_ids=[], referenced_unit_ids=[])

        self.assertIsNone(snap["assembled"])
        self.assertEqual(snap["pack_ids"], [])
        self.assertEqual(snap["pack_summaries"], [])
        self.assertEqual(snap["pack_bundle"], {"packs": [], "manifest_doc": None, "assets": []})

        req_trust, fp, summaries = host.compute_trust()
        self.assertFalse(req_trust)
        self.assertEqual(fp, "")
        self.assertEqual(summaries, [])

        available = host.get_available_custom_units()
        avail_ids = {u["id"] for u in available}
        self.assertIn("char_krst", avail_ids)
        self.assertIn("char_custom_ember_cantor", avail_ids)
        self.assertEqual(host.get_active_custom_units(), [])

        krst_entry = next(u for u in available if u["id"] == "char_krst")
        avatar_key = krst_entry["avatar_asset_key"]
        self.assertTrue(avatar_key)
        served = host.serve_asset(avatar_key)
        self.assertIsNotNone(served)
        ctype, raw = served
        self.assertEqual(ctype, "image/png")
        self.assertGreater(len(raw), 100)
        self.assertIsNotNone(host.get_asset_path(avatar_key))

    def test_implicit_unit_mount_origin_tags_cache_and_unmount(self) -> None:
        host = RoomPackSyncHost(mode="autochess", out_dir=self.tmp_dir, registry=self.registry)

        orig_assemble = LaunchAssembler.assemble
        with mock.patch.object(LaunchAssembler, "assemble", autospec=True, wraps=orig_assemble) as spy_asm:
            snap1 = host.sync(explicit_pack_ids=[], referenced_unit_ids=["char_krst"])
            self.assertEqual(spy_asm.call_count, 1)
            self.assertIn("unit.char_krst", snap1["pack_ids"])
            self.assertIn("mech.disorder_ep", snap1["pack_ids"])
            self.assertEqual(snap1["explicit_pack_ids"], [])
            self.assertEqual(snap1["implicit_unit_pack_ids"], ["unit.char_krst"])

            origin_by_id = {p["id"]: p.get("origin") for p in snap1["pack_summaries"]}
            self.assertEqual(origin_by_id["unit.char_krst"], "implicit_unit")
            self.assertEqual(origin_by_id["mech.disorder_ep"], "dependency")

            active = host.get_active_custom_units(asset_base_url="http://127.0.0.1:19101")
            self.assertEqual([u["id"] for u in active], ["char_krst"])
            self.assertTrue(active[0]["avatar_url"].startswith("http://127.0.0.1:19101/pack-assets/"))

            req_trust, fp1, _ = host.compute_trust()
            self.assertTrue(req_trust)
            self.assertEqual(len(fp1), 16)

            # Repeat call with additional non-custom official unit -> cache hit, no re-assembly!
            snap2 = host.sync(
                explicit_pack_ids=[],
                referenced_unit_ids=["char_krst", "char_002_amiya"],
            )
            self.assertEqual(spy_asm.call_count, 1)
            self.assertIs(snap2["assembled"], snap1["assembled"])

            # Serve both a non-avatar bundle asset (e.g. spine skel) and a catalog avatar
            bundle_asset_keys = [a["key"] for a in snap1["pack_bundle"]["assets"]]
            non_avatar_key = next(k for k in bundle_asset_keys if k.endswith(".skel"))
            skel_served = host.serve_asset(non_avatar_key)
            self.assertIsNotNone(skel_served)
            self.assertGreater(len(skel_served[1]), 0)

            ember_entry = next(u for u in host.get_available_custom_units() if u["id"] == "char_custom_ember_cantor")
            ember_served = host.serve_asset(ember_entry["avatar_asset_key"])
            self.assertIsNotNone(ember_served)

            # Traversal & reserved keys must be rejected
            for bad_key in ("../etc/passwd", "..", "a/b.png", "CON.png", ""):
                with self.assertRaises(ValueError):
                    host.serve_asset(bad_key)
                self.assertIsNone(host.get_asset_path(bad_key))
            self.assertIsNone(host.serve_asset("0000000000000000_missing.png"))

            # Unmount by clearing referenced_unit_ids -> bundle returns to empty
            snap3 = host.sync(explicit_pack_ids=[], referenced_unit_ids=[])
            self.assertIsNone(snap3["assembled"])
            self.assertEqual(snap3["pack_ids"], [])
            req_after, fp_after, _ = host.compute_trust()
            self.assertFalse(req_after)
            self.assertEqual(fp_after, "")
            # Host custom unit catalog & avatar serving stay intact
            self.assertIn("char_krst", {u["id"] for u in host.get_available_custom_units()})
            self.assertIsNotNone(host.serve_asset(ember_entry["avatar_asset_key"]))

    def test_explicit_plus_implicit_origin_tags_and_freeze(self) -> None:
        host = RoomPackSyncHost(mode="autochess", out_dir=self.tmp_dir, registry=self.registry)
        snap = host.sync(
            explicit_pack_ids=["ac.mod.yan_concurrent_ep"],
            referenced_unit_ids=[{"char_id": "char_krst"}],
        )
        origins = {p["id"]: p.get("origin") for p in snap["pack_summaries"]}
        self.assertEqual(origins["ac.mod.yan_concurrent_ep"], "explicit")
        self.assertEqual(origins["unit.char_krst"], "implicit_unit")
        self.assertEqual(origins["mech.disorder_ep"], "dependency")
        self.assertNotIn("mech.concurrent_ep", origins)

        _, fp_before, _ = host.compute_trust()
        host.freeze()
        self.assertTrue(host.is_frozen)

        # Non-forced sync while frozen must be a no-op preserving exact fingerprint
        frozen_snap = host.sync(explicit_pack_ids=[], referenced_unit_ids=[])
        self.assertEqual(frozen_snap["pack_ids"], snap["pack_ids"])
        _, fp_frozen, _ = host.compute_trust()
        self.assertEqual(fp_frozen, fp_before)

        # Forced sync overrides freeze
        forced_snap = host.sync(explicit_pack_ids=[], referenced_unit_ids=[], force=True)
        self.assertEqual(forced_snap["pack_ids"], [])
        host.unfreeze()
        self.assertFalse(host.is_frozen)


class TestRemotePackSyncClientAndWatcher(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="ark_remote_client_test_"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp_dir, ignore_errors=True))

        self.server_lock = threading.RLock()
        self.asset_bytes = b"hello-remote-pack-asset-bytes"
        self.asset_sha = hashlib.sha256(self.asset_bytes).hexdigest()
        self.asset_key = f"{self.asset_sha[:16]}_avatar.png"
        self.large_asset_key = f"{'a' * 16}_large.bin"
        self.redirect_asset_key = f"{'b' * 16}_redir.png"

        self.server_state: dict[str, Any] = {
            "fail_lobby": False,
            "lobby": {
                "ok": True,
                "phase": "lobby",
                "started": False,
                "members": [{"uid": "100001"}, {"uid": "100002"}],
                "pack_bundle": {"packs": [], "manifest_doc": None, "assets": []},
            },
            "join_info": {
                "ok": True,
                "phase": "started",
                "started": True,
                "tcp_address": "127.0.0.1:19100",
                "players": [{"uid": "100001"}, {"uid": "100002"}],
                "pack_bundle": {"packs": [], "manifest_doc": None, "assets": []},
            },
            "heartbeat_resp": {"ok": True, "phase": "lobby", "uid": "100002"},
            "heartbeat_count": 0,
        }

        parent = self

        class _MockRoomHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, obj: dict[str, Any], status: int = 200) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/lobby":
                    with parent.server_lock:
                        if parent.server_state["fail_lobby"]:
                            self._send_json({"ok": False, "error": "not_found"}, 500)
                            return
                        payload = json.loads(json.dumps(parent.server_state["lobby"]))
                    self._send_json(payload)
                    return

                if path == "/join-info":
                    with parent.server_lock:
                        payload = json.loads(json.dumps(parent.server_state["join_info"]))
                    self._send_json(payload)
                    return

                if path.startswith("/pack-assets/"):
                    key = path[len("/pack-assets/") :]
                    if key == parent.asset_key:
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(parent.asset_bytes)))
                        self.end_headers()
                        self.wfile.write(parent.asset_bytes)
                        return
                    if key == parent.large_asset_key:
                        big = b"X" * 2048
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(big)))
                        self.end_headers()
                        self.wfile.write(big)
                        return
                    if key == parent.redirect_asset_key:
                        self.send_response(302)
                        self.send_header("Location", "http://127.0.0.1:1/evil")
                        self.end_headers()
                        return
                    self._send_json({"ok": False, "error": "asset_not_found"}, 404)
                    return

                self._send_json({"ok": False, "error": "not_found"}, 404)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                if length > 0:
                    _ = self.rfile.read(length)
                path = self.path.split("?", 1)[0]
                if path == "/lobby/heartbeat":
                    with parent.server_lock:
                        parent.server_state["heartbeat_count"] += 1
                        payload = dict(parent.server_state["heartbeat_resp"])
                    self._send_json(payload)
                    return
                self._send_json({"ok": False, "error": "not_found"}, 404)

        self.httpd = ReusableThreadingHTTPServer(("127.0.0.1", 0), _MockRoomHandler)
        self.port = int(self.httpd.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.http_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.http_thread.start()
        self.addCleanup(self._stop_server)

        self.client = RemotePackSyncClient(
            default_port=self.port,
            extra_error_messages={"lobby_full": "房间已满（测试自定义）"},
            state_root=self.tmp_dir,
        )

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.http_thread.join(timeout=2.0)

    def _pack_bundle_fixture(self, pack_id: str = "unit.char_test") -> dict[str, Any]:
        return {
            "packs": [
                {
                    "id": pack_id,
                    "name": "测试扩展包",
                    "version": "1.0.0",
                    "description": "unit test pack",
                    "kind": "unit",
                    "origin": "implicit_unit",
                }
            ],
            "manifest_doc": {
                "schema": "ark-custom-manifest-v2",
                "operators": [{"id": "char_test", "name": "测试", "avatar_file": self.asset_key}],
            },
            "assets": [
                {
                    "key": self.asset_key,
                    "filename": "avatar.png",
                    "sha256": self.asset_sha,
                    "size": len(self.asset_bytes),
                    "url": f"/pack-assets/{self.asset_key}",
                }
            ],
        }

    def test_inspect_assert_trust_sync_bundle_and_helpers(self) -> None:
        with self.server_lock:
            self.server_state["join_info"]["pack_bundle"] = self._pack_bundle_fixture()

        insp = self.client.inspect(f"127.0.0.1:{self.port}", endpoint="/join-info")
        self.assertEqual(insp["base_url"], self.base_url)
        self.assertTrue(insp["requires_pack_trust"])
        self.assertEqual(len(insp["pack_fingerprint"]), 16)
        self.assertEqual(insp["pack_summaries"][0]["id"], "unit.char_test")
        self.assertEqual(insp["pack_summaries"][0]["origin"], "implicit_unit")

        # Untrusted or mismatched fingerprint raises PackTrustRequiredError
        with self.assertRaises(PackTrustRequiredError) as ctx:
            self.client.assert_trust(
                insp["info"],
                room_address=insp["room_address"],
                trust_remote_packs=False,
                trusted_pack_fingerprint="",
            )
        self.assertEqual(ctx.exception.pack_fingerprint, insp["pack_fingerprint"])
        self.assertEqual(ctx.exception.to_payload()["error_code"], "PACK_TRUST_REQUIRED")

        with self.assertRaises(PackTrustRequiredError):
            self.client.assert_trust(
                insp["info"],
                room_address=insp["room_address"],
                trust_remote_packs=True,
                trusted_pack_fingerprint="deadbeefdeadbeef",
            )

        # Matching fingerprint passes
        req, fp, sums = self.client.assert_trust(
            insp["info"],
            room_address=insp["room_address"],
            trust_remote_packs=True,
            trusted_pack_fingerprint=insp["pack_fingerprint"],
        )
        self.assertTrue(req)
        self.assertEqual(fp, insp["pack_fingerprint"])
        self.assertEqual(len(sums), 1)

        # sync_bundle downloads verified asset & writes local manifest
        mf_path, asset_cnt = self.client.sync_bundle(self.base_url, insp["info"])
        self.assertIsNotNone(mf_path)
        self.assertTrue(mf_path.is_file())
        self.assertEqual(asset_cnt, 1)

        # Error translation & formatting helpers
        self.assertIn("member_not_found", DEFAULT_REMOTE_ERROR_MESSAGES)
        self.assertEqual(self.client.translate_error("lobby_full"), "房间已满（测试自定义）")
        self.assertEqual(translate_remote_error("member_not_found"), "你已被房主移出房间")
        self.assertIn("超时", format_remote_net_error(TimeoutError()))

    def test_proxy_remote_pack_asset_security_and_limits(self) -> None:
        ctype, data = proxy_remote_pack_asset(self.base_url, self.asset_key, max_bytes=1024)
        self.assertEqual(ctype, "image/png")
        self.assertEqual(data, self.asset_bytes)

        # Also via client wrapper
        ctype2, data2 = self.client.proxy_asset(self.base_url, self.asset_key, max_bytes=1024)
        self.assertEqual((ctype2, data2), (ctype, data))

        # 404 -> FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            proxy_remote_pack_asset(self.base_url, "0123456789abcdef_absent.png")

        # Redirect -> ValueError (blocked by _NoRedirectHandler)
        with self.assertRaises(ValueError):
            proxy_remote_pack_asset(self.base_url, self.redirect_asset_key)

        # Oversized -> ValueError
        with self.assertRaises(ValueError):
            proxy_remote_pack_asset(self.base_url, self.large_asset_key, max_bytes=512)

        # Traversal key -> ValueError
        with self.assertRaises(ValueError):
            proxy_remote_pack_asset(self.base_url, "../secret.png")

    def test_rewrite_custom_unit_avatar_urls(self) -> None:
        units = [
            {
                "id": "char_krst",
                "is_custom_unit": True,
                "avatar_asset_key": self.asset_key,
                "avatar_url": f"{self.base_url}/pack-assets/{self.asset_key}",
            },
            {
                "id": "char_from_url_only",
                "is_custom": True,
                "avatar_url": f"http://room.example.invalid:19201/pack-assets/{self.asset_key}?v=1",
            },
            {
                "id": "char_evil",
                "is_custom_unit": True,
                "avatar_asset_key": "../etc/passwd",
                "avatar_url": "https://evil.example/x.png",
            },
            {
                "char_id": "char_002_amiya",
                "name": "阿米娅",
                "is_custom_unit": False,
            },
        ]
        rewritten = rewrite_custom_unit_avatar_urls(units, route_prefix="/api/autochess/remote-asset")
        self.assertEqual(rewritten[0]["avatar_url"], f"/api/autochess/remote-asset/{self.asset_key}")
        self.assertEqual(rewritten[1]["avatar_asset_key"], self.asset_key)
        self.assertEqual(rewritten[1]["avatar_url"], f"/api/autochess/remote-asset/{self.asset_key}")
        self.assertEqual(rewritten[2]["avatar_asset_key"], "")
        self.assertEqual(rewritten[2]["avatar_url"], "")
        self.assertNotIn("avatar_url", rewritten[3])

    def test_lobby_watcher_updates_then_mid_lobby_fp_change_triggers_awaiting_trust(self) -> None:
        lobby_updates: list[tuple[bool, str]] = []
        lobby_seen = threading.Event()
        awaiting_evt = threading.Event()
        awaiting_result: dict[str, Any] = {}
        errors: list[str] = []

        def _on_update(cur: dict[str, Any], req_trust: bool, fp: str, packs: list[dict[str, Any]]) -> None:
            del cur, packs
            lobby_updates.append((req_trust, fp))
            lobby_seen.set()

        def _on_awaiting(join_info: dict[str, Any], fp: str, packs: list[dict[str, Any]]) -> None:
            awaiting_result["join_info"] = join_info
            awaiting_result["fp"] = fp
            awaiting_result["packs"] = packs
            awaiting_evt.set()

        watcher = self.client.start_lobby_watcher(
            poll_url=f"{self.base_url}/lobby",
            join_info_url=f"{self.base_url}/join-info?uid=100002",
            heartbeat_url=f"{self.base_url}/lobby/heartbeat",
            uid="100002",
            token="tok_2",
            trust_remote_packs=False,
            trusted_pack_fingerprint="",
            on_lobby_update=_on_update,
            on_awaiting_trust=_on_awaiting,
            on_error=errors.append,
            poll_interval=0.03,
            heartbeat_interval=0.06,
        )
        self.addCleanup(watcher.stop)

        self.assertTrue(lobby_seen.wait(timeout=2.0))
        self.assertEqual(lobby_updates[0], (False, ""))

        # Host mounts an untrusted pack mid-lobby and starts the match
        bundle = self._pack_bundle_fixture("unit.char_krst")
        with self.server_lock:
            self.server_state["join_info"]["pack_bundle"] = bundle
            self.server_state["lobby"]["started"] = True
            self.server_state["lobby"]["phase"] = "started"

        self.assertTrue(awaiting_evt.wait(timeout=2.0))
        self.assertEqual(errors, [])
        _, expected_fp, _ = inspect_remote_pack_trust(self.server_state["join_info"])
        self.assertEqual(awaiting_result["fp"], expected_fp)
        self.assertEqual(awaiting_result["packs"][0]["id"], "unit.char_krst")
        watcher.stop()
        self.assertFalse(watcher.is_alive)

    def test_lobby_watcher_direct_launch_when_fingerprint_matches(self) -> None:
        bundle = self._pack_bundle_fixture("unit.char_krst")
        with self.server_lock:
            self.server_state["lobby"]["pack_bundle"] = bundle
            self.server_state["join_info"]["pack_bundle"] = bundle
            _, approved_fp, _ = inspect_remote_pack_trust(self.server_state["join_info"])

        ready_evt = threading.Event()
        ready_payload: dict[str, Any] = {}
        awaiting_called = threading.Event()

        watcher = self.client.start_lobby_watcher(
            poll_url=f"{self.base_url}/lobby",
            join_info_url=f"{self.base_url}/join-info?uid=100002",
            heartbeat_url=f"{self.base_url}/lobby/heartbeat",
            uid="100002",
            token="tok_2",
            trust_remote_packs=True,
            trusted_pack_fingerprint=approved_fp,
            on_awaiting_trust=lambda *_args: awaiting_called.set(),
            on_ready_to_launch=lambda ji, fp, packs: (
                ready_payload.update({"join_info": ji, "fp": fp, "packs": packs}),
                ready_evt.set(),
            ),
            poll_interval=0.03,
            heartbeat_interval=0.06,
        )
        self.addCleanup(watcher.stop)

        with self.server_lock:
            self.server_state["lobby"]["started"] = True
            self.server_state["lobby"]["phase"] = "started"

        self.assertTrue(ready_evt.wait(timeout=2.0))
        self.assertFalse(awaiting_called.is_set())
        self.assertEqual(ready_payload["fp"], approved_fp)

    def test_lobby_watcher_detects_kick_via_roster_and_heartbeat_and_disconnect(self) -> None:
        # 1. Kick via roster disappearance
        err_evt1 = threading.Event()
        errs1: list[str] = []
        with self.server_lock:
            self.server_state["lobby"]["members"] = [{"uid": "100001"}]  # 100002 kicked

        w1 = self.client.start_lobby_watcher(
            poll_url=f"{self.base_url}/lobby",
            uid="100002",
            on_error=lambda msg: (errs1.append(msg), err_evt1.set()),
            poll_interval=0.02,
            heartbeat_interval=10.0,
        )
        self.addCleanup(w1.stop)
        self.assertTrue(err_evt1.wait(timeout=2.0))
        self.assertEqual(errs1, ["你已被房主移出房间"])

        # 2. Kick via heartbeat member_not_found
        err_evt2 = threading.Event()
        errs2: list[str] = []
        with self.server_lock:
            self.server_state["lobby"]["members"] = [{"uid": "100001"}, {"uid": "100002"}]
            self.server_state["heartbeat_resp"] = {"ok": False, "error": "member_not_found"}

        w2 = self.client.start_lobby_watcher(
            poll_url=f"{self.base_url}/lobby",
            heartbeat_url=f"{self.base_url}/lobby/heartbeat",
            uid="100002",
            token="tok_2",
            on_error=lambda msg: (errs2.append(msg), err_evt2.set()),
            poll_interval=0.02,
            heartbeat_interval=0.03,
        )
        self.addCleanup(w2.stop)
        self.assertTrue(err_evt2.wait(timeout=2.0))
        self.assertEqual(errs2, ["你已被房主移出房间"])

        # 3. Disconnect after 4 consecutive network/poll errors
        err_evt3 = threading.Event()
        errs3: list[str] = []
        with self.server_lock:
            self.server_state["fail_lobby"] = True
            self.server_state["heartbeat_resp"] = {"ok": True}

        w3 = self.client.start_lobby_watcher(
            poll_url=f"{self.base_url}/lobby",
            uid="100002",
            on_error=lambda msg: (errs3.append(msg), err_evt3.set()),
            poll_interval=0.02,
            heartbeat_interval=10.0,
            max_consecutive_errors=4,
        )
        self.addCleanup(w3.stop)
        self.assertTrue(err_evt3.wait(timeout=2.0))
        self.assertEqual(errs3, ["与远程服务端断开连接，房间可能已关闭"])


class TestPackRoutesEnhancements(unittest.TestCase):
    def test_get_packs_exclude_kinds_filter_and_backward_compat(self) -> None:
        state = _FakeState()

        # Default (no exclude_kinds): includes unit packs
        h_all = _FakeHandler()
        self.assertTrue(handle_pack_get(h_all, state, "/api/packs", {}))
        self.assertEqual(h_all.status, HTTPStatus.OK)
        all_packs = h_all.payload["packs"]
        self.assertTrue(any(p["kind"] == "unit" for p in all_packs))
        self.assertTrue(any(p["id"] == "unit.char_krst" for p in all_packs))

        # ?exclude_kinds=unit excludes all unit.* packs
        h_no_unit = _FakeHandler()
        self.assertTrue(handle_pack_get(h_no_unit, state, "/api/packs", {"exclude_kinds": ["unit"]}))
        self.assertEqual(h_no_unit.status, HTTPStatus.OK)
        filtered = h_no_unit.payload["packs"]
        self.assertFalse(any(p["kind"] == "unit" for p in filtered))
        self.assertFalse(any(p["id"].startswith("unit.") for p in filtered))
        self.assertTrue(any(p["id"] == "mech.disorder_ep" for p in filtered))

        # Comma-separated ?exclude_kinds=unit,mechanic excludes both
        h_no_both = _FakeHandler()
        self.assertTrue(handle_pack_get(h_no_both, state, "/api/packs", {"exclude_kinds": ["unit,mechanic"]}))
        filtered_both = h_no_both.payload["packs"]
        self.assertFalse(any(p["kind"] in ("unit", "mechanic") for p in filtered_both))

    def test_post_packs_resolve_with_operator_ids(self) -> None:
        state = _FakeState()

        # String operator_ids -> resolves unit.char_krst + mech.disorder_ep
        h_res = _FakeHandler()
        self.assertTrue(
            handle_pack_post(
                h_res,
                state,
                "/api/packs/resolve",
                {"mode": "cooperate", "pack_ids": [], "operator_ids": ["char_krst"]},
            )
        )
        self.assertEqual(h_res.status, HTTPStatus.OK)
        self.assertTrue(h_res.payload["ok"])
        self.assertIn("unit.char_krst", h_res.payload["pack_ids"])
        self.assertIn("mech.disorder_ep", h_res.payload["pack_ids"])
        self.assertEqual(h_res.payload["implicit_unit_pack_ids"], ["unit.char_krst"])

        # Dict form [{"char_id": "char_krst"}] + explicit pack deduplication
        h_dict = _FakeHandler()
        self.assertTrue(
            handle_pack_post(
                h_dict,
                state,
                "/api/packs/resolve",
                {
                    "mode": "autochess",
                    "pack_ids": ["unit.char_krst"],
                    "operator_ids": [{"char_id": "char_krst"}, {"id": "char_custom_ember_cantor"}],
                },
            )
        )
        self.assertEqual(h_dict.status, HTTPStatus.OK)
        self.assertTrue(h_dict.payload["ok"])
        self.assertEqual(h_dict.payload["implicit_unit_pack_ids"], ["unit.char_custom_ember_cantor"])
        self.assertEqual(h_dict.payload["pack_ids"].count("unit.char_krst"), 1)
        self.assertIn("unit.char_custom_ember_cantor", h_dict.payload["pack_ids"])
        self.assertIn("mech.disorder_ep", h_dict.payload["pack_ids"])


if __name__ == "__main__":
    unittest.main()
