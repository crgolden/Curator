@{
    RecordedLogging = @(
        @{
            Doc   = 'ARCHITECTURE.md'
            Files = @(
                'src/curator/telemetry.py'
                'src/curator/app.py'
                'src/curator/catalog/store_backfill_service.py'
                'src/curator/psn/store_client.py'
                'src/curator/enrichment_keys_routes.py'
                'src/curator/jobs/ps_plus_walk_scheduler.py'
                'src/curator/jobs/queue_depth_monitor.py'
                'tests/test_telemetry.py'
                'tests/test_routes.py'
                'tests/test_enrichment_keys_routes.py'
            )
        }
    )
}
