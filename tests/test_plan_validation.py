from patchpilot.agents import fallback_plan, validate_plan


def _s3(registry):
	pins = {"safeparse": "1.2.0", "datekit": "1.0.0"}
	return pins, registry.audit(pins)


def test_valid_plan(registry):
	pins, findings = _s3(registry)
	plan = {"steps": [
		{"package": "safeparse", "action": "upgrade", "target_version": "2.0.0", "reason": ""},
		{"package": "datekit", "action": "upgrade", "target_version": "2.0.0", "reason": ""},
	]}
	assert validate_plan(plan, findings, registry, pins) == []


def test_wrong_order_is_rejected(registry):
	pins, findings = _s3(registry)
	plan = {"steps": [
		{"package": "datekit", "action": "upgrade", "target_version": "2.0.0", "reason": ""},
		{"package": "safeparse", "action": "upgrade", "target_version": "2.0.0", "reason": ""},
	]}
	errors = validate_plan(plan, findings, registry, pins)
	assert any("AVANT" in e for e in errors)


def test_bad_plans_are_rejected(registry):
	pins, findings = _s3(registry)
	assert validate_plan({"steps": []}, findings, registry, pins)
	errors = validate_plan({"steps": [
		{"package": "safeparse", "action": "upgrade", "target_version": "1.2.0", "reason": ""},
		{"package": "datekit", "action": "escalate", "target_version": "", "reason": ""},
		{"package": "requests", "action": "upgrade", "target_version": "9.9.9", "reason": ""},
	]}, findings, registry, pins)
	assert any("pas une version sûre" in e for e in errors)
	assert any("escalade injustifiée" in e for e in errors)
	assert any("n'est pas un paquet vulnérable" in e for e in errors)


def test_fallback_plan_is_topological(registry):
	pins, findings = _s3(registry)
	plan = fallback_plan(findings, registry)
	assert [s["package"] for s in plan["steps"]] == ["safeparse", "datekit"]
	assert validate_plan(plan, findings, registry, pins) == []
	no_fix = registry.audit({"legacycrypt": "1.4.0"})
	assert fallback_plan(no_fix, registry)["steps"][0]["action"] == "escalate"
