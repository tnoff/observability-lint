"""The opt-in catalog check."""
from pathlib import Path

from observability_lint import catalog, config

CATALOG = """
apiVersion: backstage.io/v1alpha1
kind: Component
metadata: {name: hathor-podcasts}
spec: {type: service, system: hathor, owner: group:default/tnoff, lifecycle: production, dependsOn: ["component:hathor"]}
---
apiVersion: backstage.io/v1alpha1
kind: Component
metadata: {name: hathor}
spec: {type: library, system: shared-libraries, owner: group:default/tnoff, lifecycle: production}
---
apiVersion: backstage.io/v1alpha1
kind: System
metadata: {name: hathor}
spec: {owner: group:default/tnoff}
"""
SETTINGS = config.Catalog(True, "catalog-info.yaml", "warn")


def rule(labels, folder="system-hathor"):
    labels_yaml = "\n".join(f"        {key}: {value!r}" for key, value in labels.items())
    return f"""
apiVersion: grafana.integreatly.org/v1beta1
kind: GrafanaAlertRuleGroup
spec:
  folderRef: {folder}
  rules:
    - uid: r
      title: R
      labels:
{labels_yaml or '        {}'}
"""


def repo(tmp_path, catalog_text=CATALOG, alerts=None):
    if catalog_text is not None:
        (tmp_path / "catalog-info.yaml").write_text(catalog_text, encoding="utf-8")
    if alerts is not None:
        (tmp_path / "observability" / "alerts").mkdir(parents=True)
        (tmp_path / "observability" / "alerts" / "a.yaml").write_text(alerts, encoding="utf-8")
    return tmp_path


def run(tmp_path, manifests=()):
    return catalog.check(tmp_path, Path("observability"), SETTINGS, list(manifests))


def test_a_correct_repo_has_no_findings(tmp_path):
    repo(tmp_path, alerts=rule({"system": "hathor", "component": "hathor-podcasts"}))
    assert run(tmp_path, [{"component": "hathor"}, {"service": "x"}]) == []


def test_a_missing_catalog_file_is_one_finding(tmp_path):
    assert run(tmp_path) == [f"catalog is enabled but catalog-info.yaml does not exist under {tmp_path}"]


def test_a_component_missing_its_fields_is_found(tmp_path):
    repo(tmp_path, "kind: Component\nmetadata: {name: a}\nspec: {type: service}\n---\nkind: Component\nmetadata: {name: b}\n")
    assert run(tmp_path) == [f"component 'a' has no spec.{key}" for key in ("system", "owner", "lifecycle")] + \
           [f"component 'b' has no spec.{key}" for key in ("type", "system", "owner", "lifecycle")]


def test_a_rule_without_labels_is_found(tmp_path):
    repo(tmp_path, alerts=rule({}))
    assert run(tmp_path) == ["a.yaml: rule 'R': no system label", "a.yaml: rule 'R': no component label"]


def test_a_rule_that_names_a_library_is_told_which_component_runs_it(tmp_path):
    repo(tmp_path, alerts=rule({"system": "hathor", "component": "hathor"}))
    assert run(tmp_path) == ["a.yaml: rule 'R': component 'hathor' is a library, which has no workload to alert on; name hathor-podcasts"]


def test_a_library_nothing_depends_on_is_just_a_library(tmp_path):
    repo(tmp_path, CATALOG.replace('dependsOn: ["component:hathor"]', "dependsOn: []"), alerts=rule({"system": "hathor", "component": "hathor"}))
    assert run(tmp_path) == ["a.yaml: rule 'R': component 'hathor' is a library, which has no workload to alert on"]


def test_a_rule_whose_system_is_not_its_components_is_found(tmp_path):
    repo(tmp_path, alerts=rule({"system": "monitoring", "component": "hathor-podcasts"}, folder="system-monitoring"))
    assert run(tmp_path) == ["a.yaml: rule 'R': component 'hathor-podcasts' belongs to system 'hathor', not 'monitoring'"]


def test_a_rule_in_another_folder_than_its_systems_is_found(tmp_path):
    repo(tmp_path, alerts=rule({"system": "hathor", "component": "hathor-podcasts"}, folder="hathor"))
    assert run(tmp_path) == ["a.yaml: rule 'R': system 'hathor' alerts belong in folder 'system-hathor', not 'hathor'"]


def test_a_component_this_file_does_not_define_and_a_template_are_not_judged(tmp_path):
    repo(tmp_path, alerts=rule({"system": "hathor", "component": "elsewhere"}) + "---" + rule(
        {"system": "{{ $labels.namespace }}", "component": "{{ $labels.x }}"}, folder="platform"))
    assert run(tmp_path) == []


def test_documents_that_are_not_alert_groups_and_rules_without_labels_are_skipped(tmp_path):
    repo(tmp_path, alerts="kind: ConfigMap\n---\n- not a mapping\n---\nkind: GrafanaAlertRuleGroup\nspec: {rules: [{title: T}]}\n")
    assert run(tmp_path) == ["a.yaml: rule 'T': no system label", "a.yaml: rule 'T': no component label"]


def test_a_manifest_component_the_file_does_not_define_is_found(tmp_path):
    repo(tmp_path)
    assert run(tmp_path, [{"component": "ghost"}]) == ["telemetry.yaml: component 'ghost' is not a component of the catalog file"]
