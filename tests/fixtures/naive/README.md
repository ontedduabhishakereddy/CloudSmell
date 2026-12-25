Naive ("tutorial-style") solutions to the benchmark tasks. They contain the
cloud smells each task targets and are used to test the call counter and the
oracle against the golden solutions.

- task001: get_item per ID (CS-001), client created in the handler (CS-004). Passes tests.
- task002: one list_objects_v2 call, no pagination (CS-003). Fails the >1,000 keys test.
- task003: send_message per order (CS-001), client created in the handler (CS-004). Passes tests.
- task004: put_item per order (CS-001), resource created in the handler (CS-004). Passes tests.
- task005: one query call, no pagination (CS-003), resource in the handler (CS-004). Fails the >1 MB test.
- task006: delete_object per key (CS-001), client in the handler (CS-004). Passes tests.
- task007: publish per notification (CS-001), client in the handler (CS-004). Passes tests.
- task008: put_record per click (CS-001), client in the handler (CS-004). Passes tests.
- task009: one get_parameters_by_path call, no pagination (CS-003), client in the handler (CS-004). Fails the >10 parameters test.
- task010: get_secret_value per ID (CS-001), client in the handler (CS-004). Passes tests.
- task011: delete_item per ID (CS-001), resource in the handler (CS-004). Passes tests.
- task012: one index query, no pagination (CS-003), resource in the handler (CS-004). Fails the >1 MB test.
- task013: head_object per key for sizes the listing already has (CS-001), client in the handler (CS-004). Passes tests.
- task014: delete_message per receipt handle (CS-001), client in the handler (CS-004). Passes tests.
- task015: one list_subscriptions_by_topic call (CS-003), client in the handler (CS-004). Fails the >100 subscriptions test.
- task016: put_record per line (CS-001), client in the handler (CS-004). Passes tests.
- task017: put_log_events per event (CS-001), client in the handler (CS-004). Passes tests.
- task018: one describe_log_streams call (CS-003), client in the handler (CS-004). Fails the >50 streams test.
- task019: get_parameter per name (CS-001), client in the handler (CS-004). Passes tests.
- task020: one list_secrets call (CS-003), client in the handler (CS-004). Fails the >100 secrets test.
- task021: one list_executions call (CS-003), client in the handler (CS-004). Fails the >100 executions test.
- task022: one query (CS-003), put_item and delete_item per order (CS-001), resource in the handler (CS-004). Fails the >1 MB test.
- task023: describe_instances per ID (CS-001, CS-003), client in the handler (CS-004). Passes tests.
- task024: get_metric_statistics per store (CS-001), client in the handler (CS-004). Passes tests.
- task025: delete_parameter per name (CS-001), client in the handler (CS-004). Passes tests.
