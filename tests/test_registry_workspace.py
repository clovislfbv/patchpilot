from patchpilot.registry import matches, read_pins


def test_version_specifiers():
	assert matches("1.2.0", "<2.0.0")
	assert not matches("2.0.0", "<2.0.0")
	assert matches("2.0.0", ">=2.0.0,<3")
	assert matches("1.4.0", "<=1.4.0")


def test_audit_reports_fix_and_requirements(registry):
	findings = registry.audit({"safeparse": "1.2.0", "datekit": "1.0.0", "legacycrypt": "1.4.0"})
	by_pkg = {f["package"]: f for f in findings}
	assert by_pkg["safeparse"]["safe_versions"] == ["2.0.0"]
	assert by_pkg["datekit"]["requires"]["2.0.0"] == {"safeparse": ">=2.0.0"}
	assert by_pkg["legacycrypt"]["fix_available"] is False


def test_initial_scenarios_pass_their_tests(make_ws, settings):
	for path in sorted(settings.scenarios_dir.iterdir()):
		ws, _ = make_ws(path.name)
		assert ws.run_tests_raw()["passed"], path.name


def test_workspace_confinement(make_ws):
	ws, _ = make_ws("s2_api_break")
	outside = "/".join([".."] * 3) + "/etc/passwd"
	assert ws.call("read_file", {"path": outside}, ["read_file"]).startswith("ERREUR : accès refusé")
	(ws.workdir / ".env").write_text("TOKEN=secret")
	assert "secret" in ws.call("read_file", {"path": ".env"}, ["read_file"])
	assert ".env" not in ws.list_files()


def test_write_rules(make_ws):
	ws, _ = make_ws("s2_api_break")
	allowed = ["write_file", "edit_file"]
	assert "src/**/*.py" in ws.call("write_file", {"path": "tests/test_orders.py", "content": "x = 1"}, allowed)
	assert "src/**/*.py" in ws.call("write_file", {"path": "requirements.txt", "content": "x"}, allowed)
	assert "syntaxe" in ws.call("write_file", {"path": "src/app/orders.py", "content": "def f(:"}, allowed)
	assert ws.call("edit_file", {"path": "src/app/orders.py", "old_text": "safeparse.parse(line)", "new_text": "safeparse.loads(line)"}, allowed).startswith("OK")
	assert "non autorisé" in ws.call("write_file", {"path": "src/app/x.py", "content": "x = 1"}, ["read_file"])


def test_upgrade_rules(make_ws):
	ws, _ = make_ws("s3_multi_pkg")
	out = ws.call("upgrade_package", {"name": "datekit", "version": "2.0.0"}, ["upgrade_package"])
	assert out.startswith("ERREUR : conflit de dépendances") and "safeparse>=2.0.0" in out
	assert read_pins(ws.requirements)["datekit"] == "1.0.0"
	assert ws.upgrade_package("safeparse", "2.0.0").startswith("OK")
	assert ws.upgrade_package("datekit", "2.0.0").startswith("OK")
	assert read_pins(ws.requirements) == {"datekit": "2.0.0", "safeparse": "2.0.0"}


def test_rag_finds_migration_section(registry):
	from patchpilot.rag import DocIndex

	hits = DocIndex.from_registry(registry).search("safeparse ValueError ParseError except", package="safeparse")
	assert hits and hits[0][1].source.startswith("safeparse/2.0.0/MIGRATION.md")


def test_memory_invalidation(tmp_path, registry, monkeypatch):
	from patchpilot.memory import RecipeMemory

	mem = RecipeMemory(tmp_path / "m.json", registry)
	mem.remember("safeparse", "1.2.0", "2.0.0", ["parse -> loads"], "run-1")
	assert mem.recall("safeparse", "1.1.0", "2.0.0")["stale"] is False
	monkeypatch.setattr(registry, "doc_fingerprint", lambda *a: "changed")
	assert mem.recall("safeparse", "1.2.0", "2.0.0")["stale"] is True
	assert RecipeMemory(None, registry).recall("safeparse", "1.2.0", "2.0.0") is None
