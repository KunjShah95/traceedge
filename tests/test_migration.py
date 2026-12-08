from scripts.migrate_sqlite import export, import_corpus
from traceedge import AgentEvent, EventCollector, SQLiteStorage


def test_sqlite_export_import_roundtrip(tmp_path):
    source_db = tmp_path / "source.db"
    storage = SQLiteStorage(str(source_db))
    collector = EventCollector(storage)
    for index in range(3):
        collector.emit(
            AgentEvent(trace_id="t1", span_id=f"s{index}", event_type="tool_call")
        )
    storage.close()

    corpus = tmp_path / "corpus"
    manifest = export(source_db, corpus)
    assert manifest["tables"]["events"]["rows"] == 3
    assert (corpus / "manifest.json").exists()

    target_db = tmp_path / "target.db"
    imported = import_corpus(corpus, target_db)
    assert imported["events"] == 3

    restored = SQLiteStorage(str(target_db))
    assert len(restored.get_trace("t1")) == 3
    restored.close()
