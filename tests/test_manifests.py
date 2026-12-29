"""Finding and reading manifests."""
from observability_lint import manifests


def test_find_skips_virtualenvs_and_vendored_trees(tmp_path):
    for where in ("telemetry.yaml", "svc/telemetry.yaml", "venv/lib/telemetry.yaml", "node_modules/x/telemetry.yaml"):
        (tmp_path / where).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / where).write_text("spans: {}\n", encoding="utf-8")
    assert manifests.find(tmp_path) == [tmp_path / "svc/telemetry.yaml", tmp_path / "telemetry.yaml"]


def test_an_empty_file_is_an_empty_manifest(tmp_path):
    (tmp_path / "telemetry.yaml").write_text("", encoding="utf-8")
    assert manifests.load(tmp_path / "telemetry.yaml") == {}


def test_names_are_the_union_across_manifests():
    first = {"spans": {"a": {}}, "metrics": {"m": {}}}
    second = {"spans": {"b": {}}, "logs": {"app": {}}}
    assert manifests.names([first, second]) == {"metrics": {"m"}, "spans": {"a", "b"}, "logs": {"app"}}


def test_services_come_from_service_and_the_services_map():
    assert manifests.services([{"service": "a"}, {"services": {"b": {}, "c": {}}}, {"service": 3, "services": ["x"]}, {}]) == {"a", "b", "c"}


def test_serving_services_are_those_with_server_or_consumer_spans():
    owned = {"service": "web", "spans": {"GET": {"kind": "server"}, "db": {"kind": ["client", "internal"]}}}
    worker = {"services": {"sync": {"spans": ["run"]}, "smoke": {"spans": ["probe"]}, "bare": None},
              "spans": {"run": {"kind": ["internal", "Consumer"]}, "probe": {"kind": "internal"}}}
    batch = {"service": "batch", "spans": {"run": {"kind": "internal"}}}
    assert manifests.serving_services([owned, worker, batch, {}]) == {"web", "sync"}


def test_metrics_are_named_as_the_backend_names_them(tmp_path):
    loaded = [{"metrics": {"orders.placed": {"type": "counter"}, "plain": None}}, {"spans": {}}, {"metrics": None}]
    assert manifests.metrics(loaded) == {"orders_placed": {"type": "counter"}, "plain": {}}


def test_a_metric_declared_in_several_manifests_keeps_every_manifests_label_values():
    # discord-bot: seven pods each declare worker_healthy with the workers they run, and a dashboard for one pod must
    # not be failed because another pod's manifest was read last.
    first = {"metrics": {"worker_healthy": {"type": "gauge", "labels": {"worker": {"values": ["a", "b"]}}}}}
    second = {"metrics": {"worker_healthy": {"type": "gauge", "labels": {"worker": {"values": ["b", "c"]}}}}}
    assert manifests.metrics([first, second])["worker_healthy"]["labels"] == {"worker": {"values": ["a", "b", "c"]}}


def test_a_label_without_values_in_any_manifest_is_not_limited_to_the_others_values():
    bounded = {"metrics": {"m": {"labels": {"pod": {"values": ["a"]}}}}}
    unbounded = {"metrics": {"m": {"labels": {"pod": {"unbounded": "a pod name"}}}}}
    assert manifests.metrics([bounded, unbounded])["m"]["labels"] == {"pod": {"unbounded": "a pod name"}}
    assert manifests.metrics([unbounded, bounded])["m"]["labels"] == {"pod": {"unbounded": "a pod name"}}


def test_labels_declared_by_only_some_manifests_are_all_kept():
    first = {"metrics": {"m": {"type": "gauge", "labels": {"zone": {"values": ["x"]}}}}}
    second = {"metrics": {"m": {"labels": {"queue": None}}}}
    third = {"metrics": {"m": None}}
    assert manifests.metrics([first, second, third])["m"] == {"type": "gauge", "labels": {"zone": {"values": ["x"]}, "queue": {}}}
